"""
An ensemble must EARN its weight — at the OPERATING POINT, on data it has never seen.

WHAT WENT WRONG WITHOUT THIS
----------------------------
The notebook picks the blend weight by maximising PR-AUC on VALIDATION. It chose w_gbm = 0.95
at val PR-AUC 0.3096, against LightGBM's 0.3027 — a gain, so it shipped. Nothing downstream
checked, and a weaker configuration reached production wearing the word "ensemble".

WHY PR-AUC IS NOT THE QUESTION, AND THIS GATE'S FIRST VERSION WAS WRONG TOO
--------------------------------------------------------------------------
The first version of this file compared PR-AUC on a 300k sample, and it PASSED the blend:
0.4700 against LightGBM's 0.4689. Then the same models were measured against IBM's own typology
answer key, at the threshold the platform actually decides on:

    recall at the deployed alert budget (0.25% of traffic)
        LightGBM   60.3%
        Ensemble   50.6%

Both numbers are true. PR-AUC integrates ranking quality over EVERY threshold — including the
ones nobody uses. The platform decides at ONE threshold, and a model that ranks better on
average while ranking worse where the line actually falls is worse in production. A gate that
grades on PR-AUC is grading an exam the student will never sit.

So this measures recall at the block rate the bundle ships with. It is the same question the
business asks: at the alert volume we can staff, how much laundering do we catch?

AND IT USES THE WHOLE TEST SPLIT
--------------------------------
300k rows carried 551 positives, and the difference between 0.4700 and 0.4689 is inside the
noise of 551 draws. Judging a production decision on that is not judging it. The full test
split is 4.78M rows and 8,660 positives; only the margins and the labels survive each batch, so
it costs 60 MB of memory and about a minute.
"""
from __future__ import annotations

import glob
import os

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

CATEGORICAL = {"pay_currency_c": ("pay_currency", "pay_currency"),
               "recv_currency_c": ("recv_currency", "recv_currency"),
               "pay_format_c": ("payment_format", "pay_format")}

BATCH = 200_000


def _embedding_table(path: str):
    frame = pd.read_parquet(path)
    dims = [c for c in frame.columns if c != "node"]
    lookup = pd.Series(np.arange(len(frame), dtype=np.int64), index=frame["node"].to_numpy())
    vectors = frame[dims].to_numpy(dtype=np.float64)
    del frame
    return lookup, vectors


def _score_test(bundle: dict, gold_dir: str, embeddings: str, n_train: int, n_val: int):
    """
    Every row of TEST, scored by both models. Streamed: only the two margins and the label
    survive a batch, so the memory is 4.78M x 3 floats rather than 4.78M x 27.

    TEST, never VAL. Validation is where the blend weight was chosen, and a weight graded on the
    data that chose it will always look good.
    """
    head = bundle["gnn"]["head"]
    cols = list(bundle["feature_columns"])
    numeric_cols = [c for c in cols if c not in CATEGORICAL]
    read = list(dict.fromkeys(
        numeric_cols + sorted({t for t, _ in CATEGORICAL.values()}) +
        ["row_id", "is_laundering", "src_node", "dst_node"]))

    lookup, vectors = _embedding_table(embeddings)
    zero = head.zero_embedding
    gnn_numeric = list(head.numeric)
    cat_columns = list(head.cat_columns)

    gbm_out, gnn_out, labels = [], [], []
    lo = n_train + n_val

    for part in sorted(glob.glob(os.path.join(gold_dir, "part-*.parquet"))):
        for batch in pq.ParquetFile(part).iter_batches(batch_size=BATCH, columns=read):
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
            gbm_out.append(bundle["model"].predict(frame[cols], raw_score=True).astype(np.float32))

            # A cold account is not an error: the zero vector is exactly what the network saw
            # for every node absent from the training graph, and it is what serving does.
            src = lookup.reindex(frame["src_node"]).to_numpy()
            dst = lookup.reindex(frame["dst_node"]).to_numpy()
            h_src = np.where(np.isnan(src)[:, None], zero, vectors[np.nan_to_num(src).astype(int)])
            h_dst = np.where(np.isnan(dst)[:, None], zero, vectors[np.nan_to_num(dst).astype(int)])

            gnn_out.append(head.margins(
                h_src, h_dst,
                frame[gnn_numeric].to_numpy(dtype=np.float64),
                frame[cat_columns].to_numpy(dtype=np.int64)).astype(np.float32))
            del frame

    if not labels:
        raise SystemExit(f"no TEST rows in {gold_dir}: expected row_id >= {lo:,}")

    return (np.concatenate(gbm_out), np.concatenate(gnn_out), np.concatenate(labels))


def _recall_at_budget(score: np.ndarray, y: np.ndarray, budget: float) -> tuple[int, float, float]:
    """Take the top `budget` fraction — the alerts an analyst team can actually work."""
    k = max(1, int(round(len(score) * budget)))
    top = np.argpartition(-score, k - 1)[:k]
    caught = int(y[top].sum())
    return caught, caught / max(int(y.sum()), 1), caught / k


def judge(bundle: dict, gold_dir: str, embeddings: str, metrics: dict) -> dict:
    """
    Score all three at the deployed alert budget, and give the GNN the weight it has earned.

    If the ensemble loses, `blend_weight_gbm` goes to 1.0 — the GNN stays in the bundle, still
    loaded, still scored on every request, and contributing nothing to the decision. Deliberate:
    a model you cannot see is a model you cannot compare next time, and a shadow score costs a
    millisecond.
    """
    n_train, n_val = int(metrics.get("n_train", 0)), int(metrics.get("n_val", 0))
    if not (n_train and n_val):
        raise SystemExit("the blend gate needs n_train and n_val to find the TEST split")

    budget = bundle["margin_ranker"].block_rate(bundle["margin_threshold"])
    print(f"  scoring the whole TEST split at the deployed budget ({budget:.3%} of traffic)")

    gbm, gnn, y = _score_test(bundle, gold_dir, embeddings, n_train, n_val)
    print(f"  {len(y):,} rows, {int(y.sum()):,} laundering ({y.mean():.3%})\n")

    w = float(bundle["gnn"]["blend_weight_gbm"])
    ensemble = (w * bundle["margin_ranker"](gbm)
                + (1.0 - w) * bundle["gnn"]["margin_ranker"](gnn))

    candidates = {"LightGBM": gbm, "GraphSAGE": gnn, f"Ensemble(w={w:.2f})": ensemble}
    results = {name: _recall_at_budget(score, y, budget) for name, score in candidates.items()}

    print(f"    {'':<22} {'caught':>7} {'recall':>8} {'precision':>10}")
    for name, (caught, recall, precision) in results.items():
        print(f"    {name:<22} {caught:>7,} {recall:>8.1%} {precision:>10.1%}")

    ensemble_recall = results[f"Ensemble(w={w:.2f})"][1]
    single = {"LightGBM": results["LightGBM"][1], "GraphSAGE": results["GraphSAGE"][1]}
    winner = max(single, key=single.get)

    if ensemble_recall > single[winner]:
        print(f"\n  the blend earns its weight: {ensemble_recall:.1%} > {single[winner]:.1%} "
              f"({winner} alone). Shipping w_gbm={w:.2f}.")
        return bundle

    bundle["gnn"]["blend_weight_gbm"] = 1.0 if winner == "LightGBM" else 0.0
    print(f"\n  REJECTED. At the budget this platform actually decides on, the ensemble catches "
          f"{ensemble_recall:.1%} and {winner} alone catches {single[winner]:.1%}.")
    print("  The weight was chosen on VALIDATION, by PR-AUC — a threshold-free metric, for a "
          "platform that decides at one threshold.")
    print(f"  blend_weight_gbm := {bundle['gnn']['blend_weight_gbm']:.1f}  "
          f"({winner} decides alone; the other model still scores, and still says nothing).")

    # The threshold shipped with the ensemble was fitted on the BLENDED scale. With the blend
    # gone it is a threshold for a score that is no longer computed, and applying it to a
    # different quantity is exactly how BLOCK became unreachable on this platform before.
    bundle["gnn"].pop("ensemble_threshold", None)
    print("  the ensemble threshold goes with it: it graded a score that no longer exists.")
    return bundle
