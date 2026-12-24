"""
Bring a model trained on Kaggle into the platform — through the front door.

WHY A TOOL AND NOT A COPY
-------------------------
The tempting move is to drop the Kaggle `.pkl` into `artifacts/` and restart serving. That is
exactly how this platform broke twice in one afternoon: the artifact on disk was a 15-feature
model while the code built 27, and the container image was older than the code. Both were
silent until a request arrived, and both were only possible because a model could reach
production without passing anything.

So a model from outside arrives the same way a model from the retrain DAG does:

    validated against the serving feature contract  ->  logged to MLflow  ->  registered
    ->  promoted only if it beats Production  ->  serving picks it up on next start

WHAT THE NOTEBOOK CANNOT SHIP
-----------------------------
It saves plain sklearn / lightgbm objects, deliberately: a class defined in a notebook has
module `__main__` and cannot be unpickled anywhere else. So the calibrator arrives as a bare
`IsotonicRegression`, and this tool wraps it in the repo's `Calibrator` — the object serving
actually calls (`predict_one`). Same isotonic fit, a home it can be loaded from.

    python ml/gates/import_kaggle_model.py --bundle ~/Downloads/aml_lgbm_kaggle.pkl
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import tempfile

import joblib
import mlflow
import numpy as np
import pyarrow.parquet as pq

from fincrime_core.features.aml import FEATURE_COLUMNS
from fincrime_core.scoring import bundle as bundle_io
from fincrime_core.scoring.calibration import Calibrator, MarginRanker
from ml.aml.train_gbm import BUNDLE_ARTIFACT, EXPERIMENT
from ml.evaluation.metrics import best_minority_f1
from ml.gates.blend_gate import judge

# The notebook ships `margin_grid` in the pkl now, so re-deriving it from 32M parquet rows is
# only the FALLBACK path — for a bundle exported before that change.

REQUIRED = {"model", "isotonic", "encoders", "threshold", "feature_columns"}

# Gold keeps the categoricals as text; the model was split on integer codes. The bundle
# carries the exact vocabularies it was fitted on — an encoder built anywhere else would
# permute the codes and every split would land on the wrong category.
CATEGORICAL = {"pay_currency_c": ("pay_currency", "pay_currency"),
               "recv_currency_c": ("recv_currency", "recv_currency"),
               "pay_format_c": ("payment_format", "pay_format")}


def _encode(frame, encoders):
    for code_col, (text_col, enc_key) in CATEGORICAL.items():
        text = frame[text_col].astype(str)
        if code_col == "pay_format_c":
            text = text.str.lower()
        frame[code_col] = text.map(encoders[enc_key]).fillna(-1).astype("int32")
    return frame


def val_margins(gold_dir: str, bundle: dict, n_train: int, n_val: int):
    """
    Score the VAL split, in the margin space, one parquet batch at a time.

    VAL and not TRAIN, because everything fitted here — the reference distribution and the
    decision threshold — is fitted on scores, and a model's scores on rows it memorised are
    not the scores it will produce in production.

    `row_id` carries the canonical order the gold table was written in, which is the same
    order the notebook split on: train | val | test, chronologically. So the split is
    reproducible here without re-deriving it.

    Batched deliberately. The full table is 31.9M rows and only the margin and the label
    survive each batch — 4.8M float32 is 19 MB, the frame that produced it is not.
    """
    model, cols, encoders = bundle["model"], list(bundle["feature_columns"]), bundle["encoders"]
    text_cols = {t for t, _ in CATEGORICAL.values()}
    read = [c for c in cols if c not in CATEGORICAL] + sorted(text_cols) + ["row_id", "is_laundering"]

    lo, hi = n_train, n_train + n_val
    margins, labels = [], []

    for part in sorted(glob.glob(os.path.join(gold_dir, "part-*.parquet"))):
        for batch in pq.ParquetFile(part).iter_batches(batch_size=200_000, columns=read):
            frame = batch.to_pandas()
            frame = frame[(frame["row_id"] >= lo) & (frame["row_id"] < hi)]
            if frame.empty:
                continue
            labels.append(frame.pop("is_laundering").to_numpy())
            # raw_score=True is the whole point: the summed leaf values, BEFORE the sigmoid
            # that collapses the top of the distribution into a single float.
            margins.append(model.predict(_encode(frame, encoders)[cols], raw_score=True))
            del frame

    if not margins:
        raise SystemExit(f"no VAL rows in {gold_dir}: expected row_id in [{lo:,}, {hi:,}). "
                         f"Is this the same gold export the notebook trained on?")
    return np.concatenate(margins), np.concatenate(labels)


def fit_margin_decision(bundle: dict, gold_dir: str, metrics: dict, shipped=None) -> dict:
    """
    Give the bundle a scale it can actually decide on.

    If the notebook shipped the reference distribution — which it does, since it has VAL in
    memory and re-deriving it here means streaming 32M parquet rows through LightGBM — use it.
    The re-derivation stays as a fallback for bundles exported before that, and as the answer
    to "can this be reconstructed if the notebook is lost". It can.
    """
    if shipped is not None:
        bundle["margin_threshold"] = float(bundle["threshold"])
        bundle["margin_ranker"] = MarginRanker(shipped)
        rate = bundle["margin_ranker"].block_rate(bundle["margin_threshold"])
        print(f"  reference distribution shipped by the notebook ({len(shipped):,} quantiles)")
        print(f"  margin threshold {bundle['margin_threshold']:.3f}  ->  blocks {rate:.3%} "
              f"of traffic")
        if not 0 < rate < 0.05:
            raise SystemExit(f"the threshold would block {rate:.2%} of all traffic — that is "
                             f"not a decision, it is an outage or a no-op.")
        return bundle

    n_train = int(metrics.get("n_train", 0))
    n_val = int(metrics.get("n_val", 0))
    if not (n_train and n_val):
        raise SystemExit("--gold needs n_train and n_val from the metrics JSON to find the "
                         "VAL split; pass --metrics")

    margin, y = val_margins(gold_dir, bundle, n_train, n_val)
    ranker = MarginRanker.fit(margin)
    f1, threshold = best_minority_f1(y, margin, n_thresholds=400)

    bundle["margin_ranker"] = ranker
    bundle["margin_threshold"] = float(threshold)

    rate = ranker.block_rate(threshold)
    print(f"  fitted on {len(margin):,} VAL rows ({int(y.sum()):,} laundering)")
    print(f"  margin threshold {threshold:.3f}  ->  blocks {rate:.3%} of traffic, "
          f"val minority-F1 {f1:.4f}")
    if not 0 < rate < 0.05:
        raise SystemExit(f"the threshold would block {rate:.2%} of all traffic — that is not "
                         f"a decision, it is an outage or a no-op. Refusing to ship it.")
    return bundle


def to_platform_bundle(raw: dict) -> dict:
    """Assemble what serving loads, and refuse anything it could not honestly serve."""
    missing = REQUIRED - set(raw)
    if missing:
        raise SystemExit(f"the Kaggle bundle is missing {sorted(missing)} — "
                         f"re-run the export cell in notebooks/aml_gnn_gpu.ipynb")

    declared = list(raw["feature_columns"])
    if declared != list(FEATURE_COLUMNS):
        raise SystemExit(
            f"feature contract mismatch: the model expects {len(declared)} features "
            f"{declared[:3]}..., this platform builds {len(FEATURE_COLUMNS)} "
            f"{list(FEATURE_COLUMNS)[:3]}...\n"
            f"Train the notebook against the same EDGE_FEATURES, or this model would score "
            f"every transaction against the wrong columns and return confident nonsense.")

    n = raw["model"].n_features_
    if n != len(FEATURE_COLUMNS):
        raise SystemExit(f"the model was built for {n} features; this platform builds "
                         f"{len(FEATURE_COLUMNS)}")

    # The notebook fitted a bare IsotonicRegression. Serving calls `predict_one`, so give the
    # fit a home: the same mapping, in the class the platform can load.
    calibrator = Calibrator(negative_rate=float(raw.get("negative_rate", 1.0)))
    calibrator._isotonic = raw["isotonic"]

    return {
        "model": raw["model"],
        # A MARGIN now, not a calibrated probability. The notebook picks it on the margin and
        # ships the distribution it was picked against; older bundles carry a probability here
        # and `margin_grid` is absent, which is what sends main() down the re-derivation path.
        "threshold": float(raw["threshold"]),
        "margin_grid": raw.get("margin_grid"),
        "calibrator": calibrator,
        "encoders": raw["encoders"],
        "scaler": raw.get("scaler"),
        "feature_columns": declared,
        "negative_rate": float(raw.get("negative_rate", 1.0)),
    }


def attach_gnn(bundle: dict, head_path: str, meta_path: str) -> dict:
    """
    Bolt the graph model onto the bundle — as ONE artifact, deliberately.

    The tempting alternative is a second registered model with its own lifecycle. It is a trap:
    the blend weight, the ensemble threshold and the two reference distributions are properties
    of a PAIRING, not of either model. Promote a new GBM without its GNN and the blend weight
    now describes a model that is not there — silently, because a percentile of the wrong
    distribution is still a number in [0, 1].

    One bundle, one Production stage, one thing to roll back.
    """
    from fincrime_core.scoring.gnn_head import GNNHead

    weights = dict(np.load(head_path))
    meta = json.load(open(meta_path))

    head = GNNHead(weights, meta)      # raises if the weights and the meta disagree

    if head.encoders != {k: {str(kk): int(vv) for kk, vv in v.items()}
                         for k, v in bundle["encoders"].items()}:
        raise SystemExit(
            "the GNN and the LightGBM were fitted on DIFFERENT category vocabularies. The "
            "platform encodes each transaction once, with the trees' encoders, and hands the "
            "codes to both models — so the head would look up the wrong currency's learned "
            "vector on every request, and nothing would raise. Re-export both from ONE run.")

    missing = [f for f in head.numeric if f not in FEATURE_COLUMNS]
    if missing:
        raise SystemExit(f"the GNN wants features this platform does not build: {missing}")

    bundle["gnn"] = {
        "head": head,
        "margin_ranker": MarginRanker(weights["gnn_margin_grid"]),
        "blend_weight_gbm": float(meta["blend_weight_gbm"]),
        "ensemble_threshold": float(meta["ensemble_threshold"]),
    }

    w = bundle["gnn"]["blend_weight_gbm"]
    print(f"  gnn head: {head.hidden}-dim embeddings, {len(head.numeric)} numeric features")
    print(f"  blend: {w:.0%} LightGBM / {1 - w:.0%} GraphSAGE")
    print(f"  ensemble threshold {meta['ensemble_threshold']:.6f} -> blocks "
          f"{float(meta['ensemble_block_rate']):.3%} of traffic")
    if w == 0.0:
        print("  note: the search gave LightGBM zero weight — the ensemble IS the GNN. The "
              "trees still carry every cold account, where there is no embedding to read.")
    return bundle


def log_to_mlflow(bundle: dict, metrics: dict, tracking_uri: str) -> str:
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(EXPERIMENT)

    with mlflow.start_run() as run:
        mlflow.log_metrics({k: v for k, v in metrics.items() if isinstance(v, (int, float))})
        mlflow.log_metric("decision_threshold", bundle["threshold"])
        if "margin_threshold" in bundle:
            mlflow.log_metric("margin_threshold", bundle["margin_threshold"])
            mlflow.log_metric("block_rate",
                              bundle["margin_ranker"].block_rate(bundle["margin_threshold"]))
        mlflow.set_tag("feature_columns", json.dumps(bundle["feature_columns"]))
        mlflow.set_tag("n_features", len(bundle["feature_columns"]))
        # Where it came from. A model in the registry with no provenance is a liability.
        mlflow.set_tag("trained_on", "kaggle")
        mlflow.log_params({"negative_rate": bundle["negative_rate"], "calibrated": True,
                           "feature_source": "kaggle_notebook"})

        mlflow.lightgbm.log_model(bundle["model"], artifact_path="model")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, BUNDLE_ARTIFACT)
            joblib.dump(bundle, path)
            mlflow.log_artifact(path, artifact_path="model")

        return run.info.run_id


def main() -> None:
    ap = argparse.ArgumentParser(description="Import a Kaggle-trained model into the platform")
    ap.add_argument("--bundle", required=True, help="aml_lgbm_kaggle.pkl from the Kaggle Output tab")
    ap.add_argument("--metrics", default=None,
                    help="aml_lgbm_kaggle_metrics.json (optional, but the promotion gate "
                         "compares PR-AUC — without it this model cannot be judged)")
    ap.add_argument("--out", default="artifacts/aml_lgbm.pkl")
    ap.add_argument("--gold", default="data/gold_parquet",
                    help="The gold export the notebook trained on. The VAL slice of it is where "
                         "the margin scale and the decision threshold are fitted — without it "
                         "the bundle can only decide on the saturating probability.")
    ap.add_argument("--gnn-head", default=None,
                    help="aml_gnn_head.npz — the GraphSAGE head, as numpy arrays. Without it "
                         "the platform serves LightGBM alone.")
    ap.add_argument("--gnn-meta", default=None, help="aml_gnn_meta.json")
    ap.add_argument("--embeddings", default=None,
                    help="aml_gnn_embeddings.parquet. Without it the blend cannot be verified "
                         "on held-out data, and an unverified blend does not get to vote.")
    ap.add_argument("--mlflow-uri", default=os.getenv("MLFLOW_TRACKING_URI", "http://localhost:5000"))
    ap.add_argument("--no-mlflow", action="store_true",
                    help="Write the local artifact only. The registry is how a model reaches "
                         "serving, so this leaves it OUT of production.")
    args = ap.parse_args()

    if bool(args.gnn_head) != bool(args.gnn_meta):
        raise SystemExit("--gnn-head and --gnn-meta come as a pair: the weights are unusable "
                         "without the preprocessing that produced their inputs.")

    bundle = to_platform_bundle(bundle_io.load(args.bundle))
    metrics = json.load(open(args.metrics)) if args.metrics else {}

    print(f"validated against the serving contract: {len(bundle['feature_columns'])} features")

    shipped = bundle.pop("margin_grid", None)
    if shipped is None:
        print("\nthis bundle predates the notebook shipping its own reference distribution, so"
              "\nit is being re-derived from the VAL slice of the gold export:")
    else:
        print("\nthe decision scale:")
    fit_margin_decision(bundle, args.gold, metrics, shipped=shipped)

    if args.gnn_head:
        print("\nattaching the graph model:")
        attach_gnn(bundle, args.gnn_head, args.gnn_meta)

        # THE BLEND GATE. An ensemble must earn its weight, on data the weight has never seen.
        if args.embeddings:
            print("\nthe blend gate:")
            judge(bundle, args.gold, args.embeddings, metrics)
        else:
            # No evidence, no vote. A blend that cannot be verified is a blend that does not
            # get to decide — this is the safe default, not a degraded one.
            bundle["gnn"]["blend_weight_gbm"] = 1.0
            bundle["gnn"].pop("ensemble_threshold", None)
            print("\nno --embeddings: the blend cannot be verified, so it does not vote "
                  "(blend_weight_gbm := 1.0).\n  The GNN is still in the bundle and still "
                  "scored on every request — it just says nothing until it has earned it.")
    else:
        print("\nno --gnn-head: LightGBM only.")

    joblib.dump(bundle, args.out)
    print(f"\n  wrote {args.out}")

    if args.no_mlflow:
        print("\n  --no-mlflow: NOT registered. Serving reads the registry, so this model is "
              "not in production.")
        return

    run_id = log_to_mlflow(bundle, metrics, args.mlflow_uri)
    print(f"  logged run {run_id} to MLflow '{EXPERIMENT}'")
    print("\nnow let the promotion gate judge it:")
    print("  python -m pipelines.airflow.dags.retrain_ml_model   (or run the DAG)")
    print("or register + promote by hand, then restart scoring-api to pick it up.")


if __name__ == "__main__":
    main()
