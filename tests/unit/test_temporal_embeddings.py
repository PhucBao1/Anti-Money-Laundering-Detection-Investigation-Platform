"""
An embedding must not know about the transaction it is describing.

The 91-feature model came out WORSE than the 27-feature one — on VALIDATION as well as test, which
rules out ordinary overfitting. The reason is that the embedding meant two different things:

    training   built from ALL train edges -> "how this account WILL behave"
    serving    built from last night's graph -> "how this account HAS behaved"

The trees learned the first and were served the second. Sixty-four columns, silently reversed in
time.

These tests pin the fix: a transaction's embedding comes from a snapshot that closed BEFORE it,
which is exactly what the nightly job produces in production.
"""
import datetime as dt

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")

from ml.aml.gnn import NODE_FEATURES, EdgeSAGE                      # noqa: E402
from ml.aml.temporal_embeddings import (                             # noqa: E402
    build,
    columns,
    snapshot_boundaries,
)

HIDDEN = 32
DAY = dt.datetime(2022, 9, 1)


@pytest.fixture
def frame():
    """
    Two accounts. A is DORMANT for the first half and then explodes into activity.

    That is the whole test: A's embedding on day 2 must not know about what A does on day 20. If it
    does, the model learns to recognise "an account that is about to become a mule" — which is not
    a thing anyone can know at scoring time.
    """
    # SAME NUMBER OF TRANSACTIONS in each half, different SHAPE. The snapshots are cut by volume,
    # so a fixture where 95% of the rows are in the second half puts every boundary there and the
    # first half is uniformly cold — which tests nothing.
    rows = []
    for day in range(1, 11):                       # quiet half: A pays ONE counterparty, often
        for k in range(20):
            rows.append(("A", "B", DAY + dt.timedelta(days=day, hours=k), 100.0))
    for day in range(11, 21):                      # loud half: A fans out to TWENTY
        for k in range(20):
            rows.append(("A", f"C{k}", DAY + dt.timedelta(days=day, hours=k), 5000.0))

    f = pd.DataFrame(rows, columns=["src_node", "dst_node", "timestamp", "amount_paid"])
    f["amount_received"] = f["amount_paid"]
    f["from_bank"] = f["src_node"]
    f["to_bank"] = f["dst_node"]

    both = pd.concat([f["src_node"], f["dst_node"]], ignore_index=True)
    codes, names = pd.factorize(both, sort=True)
    n = len(f)
    f["src"] = codes[:n].astype(np.int32)
    f["dst"] = codes[n:].astype(np.int32)
    f.attrs["n_nodes"] = len(names)
    return f.sort_values("timestamp").reset_index(drop=True)


@pytest.fixture
def model():
    torch.manual_seed(0)
    return EdgeSAGE(n_node_feat=len(NODE_FEATURES), n_numeric=24,
                    cat_vocab=[16, 16, 8], hidden=HIDDEN)


def test_the_columns_are_the_contract_the_platform_serves():
    from fincrime_core.features.aml import GRAPH_COLUMNS

    assert columns(HIDDEN) == GRAPH_COLUMNS


def test_snapshots_cut_by_volume_not_by_clock():
    """
    Transaction volume is not uniform. A boundary placed in a quiet week gives the next window an
    embedding built from almost nothing — and an account with no history is indistinguishable from
    an account the snapshot simply missed.
    """
    times = pd.Series(pd.to_datetime(
        ["2022-09-01"] * 90 + ["2022-09-20"] * 10))     # 90% of traffic on one day

    cuts = snapshot_boundaries(times, n_snapshots=2)
    assert len(cuts) == 1
    # An equal-TIME split would land on ~09-10 and give the second window 10 transactions.
    # Equal-COUNT lands inside the busy day.
    assert cuts[0] == pd.Timestamp("2022-09-01")


def test_an_embedding_never_contains_the_transaction_it_describes(frame, model):
    """
    THE test. A is quiet for ten days, then fans out to twenty counterparties.

    A's embedding for its day-2 payment must be built from a graph in which A has paid ONE
    counterparty. If it is built from all of train, that same vector already encodes twenty — and
    the model learns to spot an account that is about to become a mule, which is a fact nobody has
    at scoring time.
    """
    mean, scale = np.zeros(len(NODE_FEATURES)), np.ones(len(NODE_FEATURES))
    out = build(frame, model, mean, scale, n_nodes=frame.attrs["n_nodes"],
                n_snapshots=4, device="cpu")

    assert out.shape == (len(frame), 2 * HIDDEN)

    times = pd.to_datetime(frame["timestamp"])
    early = out[(times < DAY + dt.timedelta(days=10)).to_numpy()]
    late = out[(times > DAY + dt.timedelta(days=15)).to_numpy()]

    early_warm = early[np.abs(early).sum(axis=1) > 0]
    late_warm = late[np.abs(late).sum(axis=1) > 0]
    assert len(early_warm) and len(late_warm)

    # A's sender vector must MOVE once the fan-out is in the past. If it does not, the early
    # embedding already contained the late behaviour.
    assert not np.allclose(early_warm[0, :HIDDEN], late_warm[-1, :HIDDEN], atol=1e-4), (
        "A's embedding is identical before and after it fans out to twenty counterparties — the "
        "snapshot is reading the whole timeline, which is the bug this module exists to fix")


def test_the_first_window_is_cold_and_says_so(frame, model):
    """
    Transactions before the first snapshot have no graph to be embedded from. They get the ZERO
    vector — not an interpolation, not the nearest snapshot forwards. Those accounts genuinely have
    no history yet, and zeros are exactly what serving gives a cold account.
    """
    mean, scale = np.zeros(len(NODE_FEATURES)), np.ones(len(NODE_FEATURES))
    out = build(frame, model, mean, scale, n_nodes=frame.attrs["n_nodes"],
                n_snapshots=4, device="cpu")

    cold = np.abs(out).sum(axis=1) == 0
    assert cold.any(), "nothing is cold — the first window is being embedded from its own future"

    # And it is the EARLIEST transactions that are cold, not a random scatter.
    times = pd.to_datetime(frame["timestamp"]).to_numpy()
    assert times[cold].max() <= times[~cold].min()
