"""
The nightly half of the graph model: rebuild every account's embedding from tonight's graph.

WHAT THIS IS FOR
----------------
The head in the scoring API is stateless — two 32-vectors and an edge in, a logit out, in about
a millisecond. Those vectors ARE the graph, compressed. And they go stale: an account that
started fanning out to two hundred counterparties this week is still carrying the embedding of
the quiet account it was last month, and the head has no way to know that.

So this job runs the convolutions over the CURRENT graph and rewrites them.

    gold.transaction_features -> 10 features per account -> embed(x, mp) -> parquet -> Redis

IT DOES NOT RETRAIN. The convolution WEIGHTS are frozen; only the account features they are
applied to are new. Retraining is a different question with a different gate (weekly, through
the promotion DAG). Conflating the two would let a nightly cron quietly ship a new model.

WHY THE SCALER COMES FROM THE CHECKPOINT AND IS NEVER REFITTED
--------------------------------------------------------------
The obvious thing is to fit a StandardScaler on tonight's node features. It is also wrong, and
wrong in the way this platform keeps getting burned: silently. The head was trained against
inputs standardised by LAST month's mean and variance. Refit them and every embedding shifts
underneath a head that has not moved — no exception, no metric, no log line. Just a model whose
inputs drifted out from under it.
"""
from __future__ import annotations

import argparse
import json
import time

import numpy as np
import pandas as pd
import torch

from ml.aml.gnn import (
    NODE_CLIP,
    NODE_FEATURES,
    EdgeSAGE,
    message_passing_graph,
    node_features_from_edges,
    scale_node_features,
)

# What the GRAPH is made of. Not the 27 model features — those describe a TRANSACTION, and this
# job is building a picture of an ACCOUNT.
COLUMNS = ["src_node", "dst_node", "log_paid", "log_recv"]


def load_graph(source: str, limit: int | None = None) -> pd.DataFrame:
    """
    Every transfer, as (src, dst, amounts, banks).

    Amounts and banks are REBUILT rather than re-exported. Gold carries `log_paid`, because that
    is what the model wants; node features need dollars, because you cannot sum logs to get the
    log of a sum. log1p and expm1 are exact inverses, so this is a change of units, not an
    approximation.

    And `src_node` is literally "bank_account", so the bank is the prefix. A mule is defined by
    how many INSTITUTIONS it touches, not by how much money it moves.
    """
    frame = pd.read_parquet(source, columns=COLUMNS)
    if limit:
        frame = frame.head(limit)

    frame["amount_paid"] = np.expm1(frame["log_paid"].to_numpy(dtype=np.float64))
    frame["amount_received"] = np.expm1(frame["log_recv"].to_numpy(dtype=np.float64))
    # Split on the FIRST underscore: bank codes carry leading zeros ("020") and an account id
    # can itself contain underscores.
    frame["from_bank"] = frame["src_node"].str.split("_", n=1).str[0]
    frame["to_bank"] = frame["dst_node"].str.split("_", n=1).str[0]

    # Dense integer ids, because a convolution indexes into arrays. The MAPPING BACK to account
    # names is what makes the output usable at all — drop it and you have 2.07M anonymous
    # vectors that no request can ever look up.
    both = pd.concat([frame["src_node"], frame["dst_node"]], ignore_index=True)
    codes, names = pd.factorize(both, sort=True)
    n = len(frame)
    frame["src"] = codes[:n].astype(np.int32)
    frame["dst"] = codes[n:].astype(np.int32)
    frame.attrs["node_names"] = names
    return frame


def refresh(source: str, checkpoint: str, meta_path: str, out: str,
            limit: int | None = None, device: str | None = None) -> int:
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    meta = json.load(open(meta_path))
    started = time.time()

    frame = load_graph(source, limit)
    names = frame.attrs["node_names"]
    n_nodes = len(names)
    print(f"graph: {n_nodes:,} accounts, {len(frame):,} transfers  ({time.time() - started:.0f}s)")

    raw = node_features_from_edges(frame, n_nodes)
    x = torch.from_numpy(scale_node_features(
        raw, np.asarray(meta["node_scaler_mean"]), np.asarray(meta["node_scaler_scale"])))
    mp = message_passing_graph(frame["src"].to_numpy(), frame["dst"].to_numpy())
    del frame, raw

    print(f"node features: {x.shape[1]} dims, |z| max = {x.abs().max():.1f} (clip {NODE_CLIP})")

    # Built from `meta`, not from constants. The checkpoint will not load into a model with
    # different vocabulary sizes or a different hidden width — which turns a drifted
    # architecture into a load error, instead of a model that scores confidently and wrongly.
    model = EdgeSAGE(n_node_feat=len(NODE_FEATURES),
                     n_numeric=len(meta["gnn_numeric"]),
                     cat_vocab=meta["cat_vocab"],
                     hidden=int(meta["hidden"]))
    model.load_state_dict(torch.load(checkpoint, map_location="cpu"))
    model.eval().to(device)

    with torch.no_grad():
        h = model.embed(x.to(device), mp.to(device)).cpu().numpy()

    output = pd.DataFrame(h.astype(np.float32),
                          columns=[f"e{i}" for i in range(h.shape[1])])
    output.insert(0, "node", np.asarray(names, dtype=object))
    output.to_parquet(out, index=False, compression="snappy")

    cold = int((np.abs(h).sum(1) == 0).sum())
    print(f"\nwrote {out}: {len(output):,} accounts x {h.shape[1]} dims "
          f"({time.time() - started:.0f}s total)")
    print(f"  {cold:,} all-zero — no transfers in this window. A Redis MISS says exactly that "
          f"and costs no memory, so the materialiser skips them.")
    return len(output)


def main() -> None:
    ap = argparse.ArgumentParser(description="Recompute GraphSAGE node embeddings")
    ap.add_argument("--source", default="data/gold_parquet")
    ap.add_argument("--checkpoint", default="artifacts/aml_graphsage.pt")
    ap.add_argument("--meta", default="artifacts/aml_gnn_meta.json")
    ap.add_argument("--out", default="artifacts/aml_gnn_embeddings.parquet")
    ap.add_argument("--limit", type=int, default=None,
                    help="read only the first N transfers — a smoke test, not a run")
    args = ap.parse_args()

    refresh(args.source, args.checkpoint, args.meta, args.out, args.limit)
    print("\nnow put them where a 4 ms request can reach them:")
    print(f"  python pipelines/jobs/materialize_gnn_embeddings.py --embeddings {args.out}")


if __name__ == "__main__":
    main()
