"""
The nightly refresh, and the two things about it that can be silently wrong.

The convolutions run in one place (this repo, ml/aml/gnn.py) and were TRAINED in another (a
Kaggle notebook, which cannot import this repo). So there are two definitions of the same
network, and a `state_dict` is only weights — load it into a class whose shapes have drifted
and torch raises, but load it into a class whose shapes MATCH while the meaning of column 3 has
changed, and nothing raises at all. The model just scores against the wrong feature, forever.

The second is the scaler. The head was trained against inputs standardised by last month's mean
and variance. Refitting on tonight's numbers moves every embedding underneath a head that has
not moved: no exception, no metric, just a quiet drift out from under the model.
"""
import json

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")

from ml.aml.gnn import (                                              # noqa: E402
    NODE_CLIP,
    NODE_FEATURES,
    EdgeSAGE,
    message_passing_graph,
    node_features_from_edges,
    scale_node_features,
)


@pytest.fixture
def graph():
    """
    A tiny money-flow graph with a mule in it: A pays six different accounts, and H is paid by
    six different accounts. Small enough to reason about by hand.
    """
    edges = ([("A", c) for c in "BCDEFG"] +          # A scatters
             [(c, "H") for c in "BCDEFG"] +          # H gathers
             [("I", "J"), ("J", "I")])               # a quiet pair
    frame = pd.DataFrame(edges, columns=["src_node", "dst_node"])
    frame["amount_paid"] = np.linspace(100, 5000, len(frame))
    frame["amount_received"] = frame["amount_paid"]
    frame["from_bank"] = frame["src_node"]           # one bank per account, for simplicity
    frame["to_bank"] = frame["dst_node"]

    both = pd.concat([frame["src_node"], frame["dst_node"]], ignore_index=True)
    codes, names = pd.factorize(both, sort=True)
    n = len(frame)
    frame["src"] = codes[:n].astype(np.int32)
    frame["dst"] = codes[n:].astype(np.int32)
    return frame, list(names)


def test_the_node_features_see_who_an_account_deals_with_not_only_how_much(graph):
    """
    Ten features, not four. Degree and money say HOW MUCH an account moves; a mule is defined by
    WHO it moves it with. A scatterer and a quiet account can shift identical sums.
    """
    frame, names = graph
    x = node_features_from_edges(frame, len(names))

    assert x.shape == (len(names), len(NODE_FEATURES))
    a, h, i = names.index("A"), names.index("H"), names.index("I")

    out_distinct = NODE_FEATURES.index("out_distinct")
    in_distinct = NODE_FEATURES.index("in_distinct")

    assert x[a, out_distinct] == pytest.approx(np.log1p(6))   # A paid six counterparties
    assert x[h, in_distinct] == pytest.approx(np.log1p(6))    # H was paid by six
    assert x[i, out_distinct] == pytest.approx(np.log1p(1))   # I deals with one account


def test_the_message_passing_graph_is_undirected(graph):
    """
    Money flows one way; an account's CONTEXT does not. A mule that only ever RECEIVES has, on a
    directed graph, nobody to aggregate from — the one structure that defines it, many senders,
    would be invisible to the convolution. Direction is not lost: it lives in the `out_`/`in_`
    split of the node features and in the edge features.
    """
    frame, _ = graph
    mp = message_passing_graph(frame["src"].to_numpy(), frame["dst"].to_numpy())

    assert mp.shape == (2, 2 * len(frame))
    forward = set(zip(mp[0][:len(frame)].tolist(), mp[1][:len(frame)].tolist()))
    backward = set(zip(mp[0][len(frame):].tolist(), mp[1][len(frame):].tolist()))
    assert forward == {(d, s) for s, d in backward}


def test_the_scaler_is_applied_not_refitted(graph):
    """
    THE bug this module is written to prevent.

    `scale_node_features` takes a mean and a scale — it does not compute them. A function that
    fit its own StandardScaler would work perfectly in every test, in every review, and in
    production on day one; and then, quietly, as the graph grew, it would move every embedding
    relative to a head that had not moved.
    """
    frame, names = graph
    raw = node_features_from_edges(frame, len(names))

    training_mean = np.full(len(NODE_FEATURES), 1.0)
    training_scale = np.full(len(NODE_FEATURES), 2.0)

    z = scale_node_features(raw, training_mean, training_scale)
    assert z == pytest.approx((raw - 1.0) / 2.0, abs=1e-5)

    # And a different mean must give a different answer — i.e. the arguments are actually used.
    other = scale_node_features(raw, training_mean + 5.0, training_scale)
    assert not np.allclose(z, other)


def test_an_outlier_is_clipped_rather_than_allowed_to_own_a_convolution(graph):
    frame, names = graph
    raw = node_features_from_edges(frame, len(names))
    raw[0, 0] = 1e12          # one hub account, absurdly large

    z = scale_node_features(raw, np.zeros(len(NODE_FEATURES)), np.ones(len(NODE_FEATURES)))
    assert np.abs(z).max() <= NODE_CLIP


def test_a_checkpoint_loads_into_this_class_and_embeds(graph, tmp_path):
    """
    The parity that matters. The notebook trains one definition of EdgeSAGE and this repo holds
    another; a checkpoint that will not load here means the nightly job cannot exist, and a
    checkpoint that loads into DRIFTED shapes means it exists and is wrong.

    This builds the model the way the refresh job does — from `meta`, not from constants — so a
    vocabulary or a width that has moved becomes a LOAD ERROR rather than a silent mis-score.
    """
    frame, names = graph
    meta = {"hidden": 32, "cat_vocab": [16, 16, 8], "gnn_numeric": [f"f{i}" for i in range(24)]}

    trained = EdgeSAGE(n_node_feat=len(NODE_FEATURES), n_numeric=len(meta["gnn_numeric"]),
                       cat_vocab=meta["cat_vocab"], hidden=meta["hidden"])
    torch.save(trained.state_dict(), tmp_path / "ckpt.pt")
    json.dump(meta, open(tmp_path / "meta.json", "w"))

    loaded = EdgeSAGE(n_node_feat=len(NODE_FEATURES), n_numeric=len(meta["gnn_numeric"]),
                      cat_vocab=meta["cat_vocab"], hidden=meta["hidden"])
    loaded.load_state_dict(torch.load(tmp_path / "ckpt.pt"))
    loaded.eval()

    raw = node_features_from_edges(frame, len(names))
    x = torch.from_numpy(scale_node_features(raw, np.zeros(10), np.ones(10)))
    mp = message_passing_graph(frame["src"].to_numpy(), frame["dst"].to_numpy())

    with torch.no_grad():
        h = loaded.embed(x, mp)

    assert h.shape == (len(names), meta["hidden"])
    assert torch.isfinite(h).all()

    # The mule and the quiet account must not embed to the same place — if they did, the whole
    # graph model would be an expensive way to compute nothing.
    a, i = names.index("A"), names.index("I")
    assert not torch.allclose(h[a], h[i])


def test_a_drifted_architecture_is_a_load_error_not_a_silent_mis_score(tmp_path):
    """
    Widen the convolutions in the notebook and forget to move EMBEDDING_DIM, and every Redis
    lookup returns the wrong number of floats. torch must refuse the checkpoint here, loudly,
    rather than letting a half-right model reach the online store.
    """
    wide = EdgeSAGE(n_node_feat=10, n_numeric=24, cat_vocab=[16, 16, 8], hidden=64)
    torch.save(wide.state_dict(), tmp_path / "wide.pt")

    narrow = EdgeSAGE(n_node_feat=10, n_numeric=24, cat_vocab=[16, 16, 8], hidden=32)
    with pytest.raises(RuntimeError, match="size mismatch"):
        narrow.load_state_dict(torch.load(tmp_path / "wide.pt"))
