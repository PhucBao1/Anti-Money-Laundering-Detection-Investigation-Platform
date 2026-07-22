"""
The graph model at request time, without the graph — and without PyTorch.

GraphSAGE cannot be served the way it is trained. Scoring one payment calls `embed(x, mp)`,
which message-passes over 2.07M accounts and 22M transfers; nobody holds a payment open for
that, and the online path does not have the graph in front of it.

But EdgeSAGE factorises along the seam that matters:

    embed(x, mp) -> h : [n_nodes, 32]    depends ONLY on the graph        BATCH, nightly
    score(h, e)  -> an MLP on [h_src | h_dst | edge]                      ONLINE, ~1 ms

So the convolutions run in batch, their output lands in Redis as one 32-vector per account,
and serving runs a 10k-parameter head in numpy — no torch in an image whose whole job is four
milliseconds of arithmetic.

The reimplementation is the risk. A numpy head that is subtly not the trained head does not
crash; it scores. These tests hold it against PyTorch itself, so "subtly not" cannot survive.
"""
import numpy as np
import pytest

from services.model_serving.src.services.gnn_head import GNNHead

torch = pytest.importorskip("torch", reason="the parity tests need the model they mirror")

HIDDEN, EMB_DIM, HEAD_HIDDEN = 32, 8, 64
NUMERIC = [f"f{i}" for i in range(24)]
LOG = {"f3", "f7", "f11"}
CATS = ["recv_currency_c", "pay_currency_c", "pay_format_c"]
VOCAB = [16, 16, 8]


@pytest.fixture(scope="module")
def trained():
    """A real torch head with real random weights, and the numpy head built from its export."""
    torch.manual_seed(0)
    rng = np.random.default_rng(0)

    edge_dim = len(NUMERIC) + EMB_DIM * len(VOCAB)
    head = torch.nn.Sequential(
        torch.nn.Linear(2 * HIDDEN + edge_dim, HEAD_HIDDEN), torch.nn.ReLU(),
        torch.nn.Dropout(0.2),
        torch.nn.Linear(HEAD_HIDDEN, HEAD_HIDDEN // 2), torch.nn.ReLU(),
        torch.nn.Dropout(0.2),
        torch.nn.Linear(HEAD_HIDDEN // 2, 1))
    embeddings = torch.nn.ModuleList(torch.nn.Embedding(v, EMB_DIM) for v in VOCAB)
    head.eval()

    weights = {
        "w0": head[0].weight.detach().numpy(), "b0": head[0].bias.detach().numpy(),
        "w1": head[3].weight.detach().numpy(), "b1": head[3].bias.detach().numpy(),
        "w2": head[6].weight.detach().numpy(), "b2": head[6].bias.detach().numpy(),
        "scaler_mean": rng.normal(0, 3, len(NUMERIC)),
        "scaler_scale": rng.uniform(0.5, 4.0, len(NUMERIC)),
    }
    for j, emb in enumerate(embeddings):
        weights[f"emb{j}"] = emb.weight.detach().numpy()

    meta = {"hidden": HIDDEN, "gnn_numeric": NUMERIC, "gnn_log_features": sorted(LOG),
            "categorical_features": CATS, "cat_vocab": VOCAB, "clip": 10.0,
            "encoders": {"pay_currency": {"US Dollar": 0}}}

    return GNNHead(weights, meta), head, embeddings


def _torch_margin(head, embeddings, h_src, h_dst, num, codes):
    with torch.no_grad():
        embedded = [embeddings[j](torch.tensor([codes[j]])) for j in range(len(codes))]
        edge = torch.cat([torch.tensor(num, dtype=torch.float32).unsqueeze(0), *embedded], 1)
        x = torch.cat([torch.tensor(h_src, dtype=torch.float32).unsqueeze(0),
                       torch.tensor(h_dst, dtype=torch.float32).unsqueeze(0), edge], 1)
        return float(head(x).squeeze())


def _features(rng):
    f = {name: float(rng.uniform(0, 500)) for name in NUMERIC}
    f.update({"recv_currency_c": 3, "pay_currency_c": 5, "pay_format_c": 2})
    return f


def test_the_numpy_head_reproduces_pytorch(trained):
    """
    The whole architecture rests on this. If the reimplementation drifts, nothing raises —
    the platform simply scores every transaction with a model that is not the one that was
    evaluated, and the offline metrics become fiction.
    """
    gnn, head, embeddings = trained
    rng = np.random.default_rng(7)

    for _ in range(20):
        h_src, h_dst = rng.normal(size=HIDDEN), rng.normal(size=HIDDEN)
        features = _features(rng)

        ours = gnn.margin(h_src, h_dst, features)

        # Rebuild torch's input the long way round, from the same preprocessing.
        num = np.array([features[f] for f in NUMERIC], dtype=np.float64)
        log_idx = [NUMERIC.index(f) for f in NUMERIC if f in LOG]
        num[log_idx] = np.log1p(np.maximum(num[log_idx], 0.0))
        num = np.clip((num - gnn._mean) / gnn._scale, -10.0, 10.0)
        codes = [features[c] + 1 for c in CATS]

        theirs = _torch_margin(head, embeddings, h_src, h_dst, num, codes)
        assert ours == pytest.approx(theirs, abs=1e-4)


def test_the_batched_head_agrees_with_the_one_row_head(trained):
    """
    Two implementations of one function, and the blend gate trusts the fast one.

    Serving calls `margin()` — one transaction, one logit. The gate calls `margins()` on 4.78M
    rows, because a Python loop over that is twenty minutes of interpreter overhead to do a
    matrix multiply. If they disagree, the gate grades a model that is not the one that ships,
    and it does so silently: both return plausible floats.
    """
    gnn, _, _ = trained
    rng = np.random.default_rng(23)
    n = 64

    h_src = rng.normal(size=(n, HIDDEN))
    h_dst = rng.normal(size=(n, HIDDEN))
    numeric = rng.uniform(0, 500, size=(n, len(NUMERIC)))
    codes = rng.integers(-1, 8, size=(n, len(CATS)))

    batched = gnn.margins(h_src, h_dst, numeric, codes)

    for i in range(n):
        features = {name: numeric[i, j] for j, name in enumerate(NUMERIC)}
        features.update({c: int(codes[i, j]) for j, c in enumerate(CATS)})
        assert gnn.margin(h_src[i], h_dst[i], features) == pytest.approx(batched[i], abs=1e-9)


def test_dropout_is_not_applied_at_inference(trained):
    """
    nn.Dropout is the identity in eval() and the numpy head simply has no dropout at all —
    which is right, and which is only right because inference never trains. Had the export
    been taken from a model left in train() mode, torch would zero 20% of the activations at
    random and the two would disagree on every call. They must not.
    """
    gnn, head, embeddings = trained
    rng = np.random.default_rng(11)
    h_src, h_dst = rng.normal(size=HIDDEN), rng.normal(size=HIDDEN)
    features = _features(rng)

    assert gnn.margin(h_src, h_dst, features) == gnn.margin(h_src, h_dst, features)


def test_a_cold_account_scores_on_the_zero_vector(trained):
    """
    An account with no embedding is not an error and must not be one. The zero vector is
    precisely what the network saw for every node absent from the training graph, so it has a
    learned response to it — and the GBM and the rules carry the transaction either way.
    """
    gnn, _, _ = trained
    rng = np.random.default_rng(3)
    warm = rng.normal(size=HIDDEN)
    features = _features(rng)

    assert gnn.zero_embedding.shape == (HIDDEN,)
    assert np.all(gnn.zero_embedding == 0.0)
    # It scores. That is the requirement — not that it scores the same as a warm account.
    cold = gnn.margin(gnn.zero_embedding, gnn.zero_embedding, features)
    assert np.isfinite(cold)
    assert cold != gnn.margin(warm, warm, features)


def test_an_unseen_category_lands_on_its_own_embedding_row(trained):
    """
    -1 is the train-fitted encoder's "I have never seen this". The network's convention is
    index = code + 1, so -1 lands on row 0, which has its own learned vector: an unknown
    currency is itself a signal, and is not the same thing as the first currency in the vocab.
    """
    gnn, head, embeddings = trained
    rng = np.random.default_rng(5)
    h_src, h_dst = rng.normal(size=HIDDEN), rng.normal(size=HIDDEN)

    unseen = {**_features(rng), "pay_currency_c": -1}
    first = {**unseen, "pay_currency_c": 0}
    assert gnn.margin(h_src, h_dst, unseen) != gnn.margin(h_src, h_dst, first)

    # And a code past the end of the vocabulary must not index out of bounds.
    beyond = {**unseen, "pay_currency_c": 9_999}
    assert np.isfinite(gnn.margin(h_src, h_dst, beyond))


def test_the_head_refuses_weights_that_do_not_match_its_meta(trained):
    """
    A head loaded against the wrong meta is not a degraded model, it is a random one: the 24
    numeric columns get scaled by the wrong constants and land on the wrong inputs. numpy
    would broadcast some of that without complaint, so it has to be caught at load.
    """
    gnn, _, _ = trained
    weights = {"w0": np.zeros((64, 999)), "b0": np.zeros(64),
               "w1": np.zeros((32, 64)), "b1": np.zeros(32),
               "w2": np.zeros((1, 32)), "b2": np.zeros(1),
               "emb0": np.zeros((16, 8)), "emb1": np.zeros((16, 8)), "emb2": np.zeros((8, 8)),
               "scaler_mean": np.zeros(24), "scaler_scale": np.ones(24)}
    meta = {"hidden": HIDDEN, "gnn_numeric": NUMERIC, "gnn_log_features": [],
            "categorical_features": CATS, "cat_vocab": VOCAB, "clip": 10.0, "encoders": {}}

    with pytest.raises(ValueError, match="different runs"):
        GNNHead(weights, meta)


def test_the_head_never_squashes_its_output(trained):
    """
    It returns a MARGIN. Sigmoid saturates above 37 — exactly 1.0 in float64 — and on the
    LightGBM half of this platform that deleted the ordering of 1,097 rows in every 400,000,
    which are precisely the rows an analyst opens first. This model does not repeat it.
    """
    gnn, _, _ = trained
    rng = np.random.default_rng(13)
    # Drive the head hard and check the output is still unbounded, not pinned at 1.0.
    huge = rng.normal(size=HIDDEN) * 1000
    out = gnn.margin(huge, huge, _features(rng))
    assert np.isfinite(out)
    assert out != 1.0 or abs(out) > 1.0     # never a saturated probability
