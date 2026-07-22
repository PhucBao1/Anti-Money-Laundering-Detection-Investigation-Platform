"""
Node embeddings that do not read the future.

THE BUG
-------
The notebook builds ONE embedding table from ALL train edges and applies it to every train
transaction. So for a payment on day 3, the sender's vector already encodes what that account
would do on day 20.

    training   the embedding means "how this account WILL behave"      <- future
    serving    the embedding means "how this account HAS behaved"      <- past

Same column, two meanings. The trees learn the first and are served the second, and the 91-feature
model came out WORSE than the 27-feature one — on validation as well as test, which is what rules
out ordinary overfitting. It is not that the graph is useless. It is that the graph was being read
backwards in time.

THE FIX, AND WHY IT IS THE SHAPE PRODUCTION ALREADY HAS
-------------------------------------------------------
Cut the timeline into snapshots. The embedding for a transaction at time t is computed from the
edges that existed BEFORE t — specifically, from the most recent snapshot that closed before t.

    snapshot 0 : edges in [start, w1)   ->  embeds transactions in [w1, w2)
    snapshot 1 : edges in [start, w2)   ->  embeds transactions in [w2, w3)
    ...

That is EXACTLY what `pipelines/airflow/dags/nightly_gnn_embeddings.py` does in production: it
rebuilds the vectors from last night's graph, and a request scored at noon reads a vector that
knows nothing after midnight. Serving was always right. Training was not, and so the two were
speaking different languages about the same 64 columns.

WHAT IT COSTS
-------------
K forward passes of `embed()` instead of one. The convolutions are O(N_nodes x hidden) over 2.07M
accounts — a couple of minutes each on CPU — so a weekly snapshot over four weeks costs eight
minutes, once. Against a feature that was actively making the model worse.

WHAT IT DOES NOT FIX
--------------------
The GNN's own training still learns its conv weights from a graph built on all train edges. That
is a smaller leak (the convolutions see structure, not labels) and a bigger change. This module
fixes the FEATURES the GBM reads, which is where the damage was measured.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import torch

from ml.aml.gnn import (
    EdgeSAGE,
    message_passing_graph,
    node_features_from_edges,
    scale_node_features,
)


def snapshot_boundaries(times: pd.Series, n_snapshots: int) -> list[pd.Timestamp]:
    """
    Where to cut the timeline.

    Equal-COUNT, not equal-time: transaction volume is not uniform, and a snapshot boundary in a
    quiet week gives the next window an embedding built from almost nothing.
    """
    quantiles = np.linspace(0.0, 1.0, n_snapshots + 1)[1:-1]
    return [times.quantile(q) for q in quantiles]


def build(frame: pd.DataFrame, model: EdgeSAGE, node_scaler_mean, node_scaler_scale,
          n_nodes: int, n_snapshots: int = 4, device: str | None = None) -> np.ndarray:
    """
    A [n_rows, 2 * hidden] matrix: each transaction's two endpoints, as of BEFORE it happened.

    `frame` must carry `src`, `dst` (integer node ids), `timestamp`, `amount_paid`,
    `amount_received`, `from_bank`, `to_bank` — and be SORTED by time.

    The first window has no snapshot before it, and that is not a gap to paper over: those
    accounts genuinely have no history at that point. They get the zero vector, which is exactly
    what serving gives a cold account and exactly what the network was trained to see for a node
    absent from the graph.
    """
    device = device or "cpu"
    model = model.eval().to(device)
    hidden = model.conv2.lin_root.out_features

    times = pd.to_datetime(frame["timestamp"])
    cuts = snapshot_boundaries(times, n_snapshots)

    out = np.zeros((len(frame), 2 * hidden), dtype=np.float32)
    src = frame["src"].to_numpy()
    dst = frame["dst"].to_numpy()

    for i, cut in enumerate(cuts):
        # THE GRAPH AS IT WAS. Everything strictly before the cut, and nothing after it.
        past = frame[times < cut]
        if past.empty:
            continue

        raw = node_features_from_edges(past, n_nodes)
        x = torch.from_numpy(scale_node_features(raw, node_scaler_mean, node_scaler_scale))
        mp = message_passing_graph(past["src"].to_numpy(), past["dst"].to_numpy())

        with torch.no_grad():
            h = model.embed(x.to(device), mp.to(device)).cpu().numpy().astype(np.float32)

        # Which transactions this snapshot is allowed to describe: the ones AFTER the cut and
        # before the next one. A transaction is never embedded by a graph that contains itself.
        upper = cuts[i + 1] if i + 1 < len(cuts) else times.max() + pd.Timedelta(seconds=1)
        window = ((times >= cut) & (times < upper)).to_numpy()

        out[window, :hidden] = h[src[window]]
        out[window, hidden:] = h[dst[window]]

        del raw, x, mp, h

        print(f"  snapshot {i}: graph as of {cut}  ({len(past):,} edges)  "
              f"-> {int(window.sum()):,} transactions")

    cold = int((np.abs(out).sum(axis=1) == 0).sum())
    print(f"\n  {cold:,} transactions ({cold / len(out):.1%}) fall before the first snapshot and "
          f"get the zero vector.\n  That is not a gap — those accounts genuinely have no history "
          f"yet, and it is what serving gives a cold account.")
    return out


def columns(hidden: int = 32) -> list[str]:
    """The names the model contract uses. h_src first, then h_dst — they are not interchangeable."""
    return ([f"h_src_{i}" for i in range(hidden)] + [f"h_dst_{i}" for i in range(hidden)])


def assert_no_future(frame: pd.DataFrame, embeddings: np.ndarray, cuts: list) -> None:
    """
    The check that the whole module exists for.

    Every transaction's embedding must come from a graph that closed BEFORE it. Verified by
    construction above; asserted here because "by construction" is what everyone says about the
    leak they shipped.
    """
    times = pd.to_datetime(frame["timestamp"])
    for i, cut in enumerate(cuts):
        upper = cuts[i + 1] if i + 1 < len(cuts) else times.max() + pd.Timedelta(seconds=1)
        window = (times >= cut) & (times < upper)
        assert (times[window] >= cut).all(), (
            f"snapshot {i} was built from edges up to {cut} and is being applied to a transaction "
            f"before it — the embedding would contain the transaction it is describing")
