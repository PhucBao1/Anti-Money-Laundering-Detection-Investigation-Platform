"""
A candidate must BEAT the model it would replace. On this platform's data, at the operating point.

WHY THIS DOES NOT READ metrics.json
-----------------------------------
Because a metrics file is a CLAIM, and the claim is what is being audited. It was produced by the
same notebook that produced the model, on a machine nobody here controls, and it reports whatever
the author chose to report. Two candidates measured on two different splits with two different
thresholds are not comparable, and a gate that compares their JSON files is a gate that compares
their authors' habits.

So this scores BOTH models — the candidate and whatever is in Production — on the SAME rows, at
the SAME alert budget, and asks the only question the business asks:

    at the alert volume we can staff, how much laundering does each one catch?

WHY THE OPERATING POINT AND NOT PR-AUC
--------------------------------------
This platform learned that the hard way, twice in one day. PR-AUC integrates ranking quality over
EVERY threshold, including the ones nobody uses. The blend gate's first version compared PR-AUC on
a 300k sample and PASSED an ensemble that, at the deployed threshold, caught 50.6% of labelled
laundering where LightGBM alone caught 60.3%.

A model that ranks better on average while ranking worse where the line actually falls is worse in
production. Grade the exam the student will sit.

BUDGET, NOT THRESHOLD
---------------------
The two models' thresholds are their own — the 27-feature model blocks 0.26% of traffic, the
91-feature candidate 0.085%. Comparing them at their own thresholds compares two different
businesses. So both are scored at ONE budget: the incumbent's, because that is the alert volume
the analyst team is actually staffed for.
"""
from __future__ import annotations

import argparse
import glob
import os

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from fincrime_core.scoring import bundle as bundle_io

CATEGORICAL = {"pay_currency_c": ("pay_currency", "pay_currency"),
               "recv_currency_c": ("recv_currency", "recv_currency"),
               "pay_format_c": ("payment_format", "pay_format")}


def _embeddings(path: str):
    frame = pd.read_parquet(path)
    dims = [c for c in frame.columns if c != "node"]
    lookup = pd.Series(np.arange(len(frame), dtype=np.int64), index=frame["node"].to_numpy())
    vectors = frame[dims].to_numpy(dtype=np.float32)
    del frame
    return lookup, vectors


def _score(bundle: dict, gold_dir: str, embeddings: str | None,
           n_train: int, n_val: int) -> tuple[np.ndarray, np.ndarray]:
    """
    Every row of TEST, in this model's own feature space.

    A 27-feature model and a 91-feature model do not read the same columns, and asking them to is
    the mismatch that 500'd every request on this platform once. Each is fed what it declares.
    """
    cols = list(bundle["feature_columns"])
    wants_graph = any(c.startswith("h_") for c in cols)
    base = [c for c in cols if not c.startswith("h_")]
    numeric = [c for c in base if c not in CATEGORICAL]

    read = list(dict.fromkeys(
        numeric + sorted({t for t, _ in CATEGORICAL.values()}) +
        ["row_id", "is_laundering"] + (["src_node", "dst_node"] if wants_graph else [])))

    if wants_graph:
        if not embeddings:
            raise SystemExit(f"this model declares {len(cols)} features including the graph "
                             f"embeddings, so it cannot be scored without --embeddings")
        lookup, vectors = _embeddings(embeddings)

    margins, labels = [], []
    lo = n_train + n_val

    for part in sorted(glob.glob(os.path.join(gold_dir, "part-*.parquet"))):
        for batch in pq.ParquetFile(part).iter_batches(batch_size=200_000, columns=read):
            frame = batch.to_pandas()
            frame = frame[frame["row_id"] >= lo]
            if frame.empty:
                continue

            for code, (text_col, enc_key) in CATEGORICAL.items():
                text = frame[text_col].astype(str)
                if code == "pay_format_c":
                    text = text.str.lower()
                frame[code] = text.map(bundle["encoders"][enc_key]).fillna(-1).astype("int32")

            labels.append(frame["is_laundering"].to_numpy().astype(np.int8))

            X = frame[base].to_numpy(dtype=np.float32)
            if wants_graph:
                src = lookup.reindex(frame["src_node"]).to_numpy()
                dst = lookup.reindex(frame["dst_node"]).to_numpy()
                # A cold account is zeros — exactly what training saw, and exactly what serving
                # will do (libs/fincrime_core/src/fincrime_core/features/aml.py).
                h_src = np.where(np.isnan(src)[:, None], 0.0,
                                 vectors[np.nan_to_num(src).astype(np.int64)])
                h_dst = np.where(np.isnan(dst)[:, None], 0.0,
                                 vectors[np.nan_to_num(dst).astype(np.int64)])
                X = np.hstack([X, h_src.astype(np.float32), h_dst.astype(np.float32)])

            margins.append(bundle["model"].predict(X, raw_score=True).astype(np.float32))
            del frame, X

    if not labels:
        raise SystemExit(f"no TEST rows in {gold_dir}: expected row_id >= {lo:,}")
    return np.concatenate(margins), np.concatenate(labels)


def _at_budget(score: np.ndarray, y: np.ndarray, budget: float):
    k = max(1, int(round(len(score) * budget)))
    top = np.argpartition(-score, k - 1)[:k]
    caught = int(y[top].sum())
    return k, caught, caught / max(int(y.sum()), 1), caught / k


def judge(candidate: dict, incumbent: dict, gold_dir: str, embeddings: str | None,
          metrics: dict) -> bool:
    """True if the candidate should be promoted."""
    n_train, n_val = int(metrics["n_train"]), int(metrics["n_val"])

    # The INCUMBENT's budget. It is the alert volume the analyst team is staffed for, and a
    # candidate that only wins by raising it is not a better model, it is a bigger queue.
    budget = incumbent["margin_ranker"].block_rate(incumbent["margin_threshold"])
    print(f"  budget: {budget:.3%} of traffic — the incumbent's, because that is what the "
          f"analyst team is staffed for\n")

    results = {}
    for name, bundle in (("Production", incumbent), ("candidate", candidate)):
        margin, y = _score(bundle, gold_dir, embeddings, n_train, n_val)
        alerts, caught, recall, precision = _at_budget(margin, y, budget)
        results[name] = (caught, recall, precision)
        print(f"    {name:<12} {len(bundle['feature_columns']):>3} features   "
              f"{alerts:>7,} alerts   {caught:>6,} caught   recall {recall:>6.1%}   "
              f"precision {precision:>6.1%}")

    _, prod_recall, _ = results["Production"]
    _, cand_recall, _ = results["candidate"]

    if cand_recall > prod_recall:
        print(f"\n  PROMOTE: {cand_recall:.1%} > {prod_recall:.1%} at the same alert volume.")
        return True

    print(f"\n  REJECTED: the candidate catches {cand_recall:.1%} where Production catches "
          f"{prod_recall:.1%}, at the same alert volume.")
    print("  A model is not better because it is newer, or because it has more features.")
    return False


def main() -> None:
    ap = argparse.ArgumentParser(description="Should this model replace the one in Production?")
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--incumbent", default="artifacts/aml_lgbm.pkl")
    ap.add_argument("--metrics", required=True)
    ap.add_argument("--gold", default="data/gold_parquet")
    ap.add_argument("--embeddings", default=None,
                    help="required if either model declares the 91-feature contract")
    args = ap.parse_args()

    import json

    candidate = bundle_io.load(args.candidate)
    incumbent = bundle_io.load(args.incumbent)
    metrics = json.load(open(args.metrics))

    # The candidate arrives from a notebook and carries `threshold` (a margin) plus the
    # distribution it was picked against. Give it the same shape the incumbent has.
    if "margin_threshold" not in candidate:
        from fincrime_core.scoring.calibration import MarginRanker
        candidate["margin_threshold"] = float(candidate["threshold"])
        candidate["margin_ranker"] = MarginRanker(candidate["margin_grid"])

    print(f"candidate : {len(candidate['feature_columns'])} features, "
          f"{candidate['model'].booster_.num_trees():,} trees")
    print(f"incumbent : {len(incumbent['feature_columns'])} features, "
          f"{incumbent['model'].booster_.num_trees():,} trees\n")

    promote = judge(candidate, incumbent, args.gold, args.embeddings, metrics)
    raise SystemExit(0 if promote else 1)


if __name__ == "__main__":
    main()
