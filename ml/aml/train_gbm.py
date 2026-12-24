"""
LightGBM baseline for IBM AML laundering detection.

Discipline:
  * fit on TRAIN, early-stop + pick the decision threshold on VAL, report on TEST
    exactly once. Tuning against test would quietly inflate the number.
  * `categorical_feature` is declared so LightGBM uses native categorical splits.
    Feeding the integer codes as plain numerics implies a false ordering
    ("Euro"(1) < "Yuan"(2)) and lets the tree split on a meaningless threshold.
  * early stopping optimises average_precision (PR-AUC), not accuracy or ROC-AUC:
    at a ~0.1% positive rate both are dominated by the negative class.

Usage:
    python -m ml.aml.train_gbm --end-time "2022-09-08 12:36"
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import warnings
import mlflow

import joblib
import lightgbm as lgb
import numpy as np

from ml.aml import config as C
from fincrime_core.scoring.calibration import Calibrator, sample_weights
from ml.aml.data import CATEGORICAL_FEATURES, build_dataset
from ml.evaluation.metrics import best_minority_f1, fraud_metrics, minority_f1

warnings.filterwarnings("ignore", category=FutureWarning)


def pick_threshold(y_true, y_score, cost_fn: float = 100.0, cost_fp: float = 1.0,
                   sample_weight=None):
    """
    Choose the decision threshold on VAL by minimising expected business cost.
    Missing laundering (FN) costs far more than reviewing a clean transfer (FP),
    so the F1-optimal threshold is the wrong objective here.

    Run this on CALIBRATED scores. On raw ones the number it returns is a point on a
    distribution nobody can interpret; on calibrated ones it is a probability, and the
    cost trade-off it encodes is one a compliance officer can be shown and can argue
    with.

    `sample_weight` matters as much as the costs: on a downsampled validation set the
    false positives are undercounted by 1/rate, so the unweighted optimum sits far too
    low — it would happily flag a hundred clean customers it never has to pay for.
    """
    y_true = np.asarray(y_true).astype(int)
    y_score = np.asarray(y_score, dtype=float)
    weight = (np.ones(len(y_true)) if sample_weight is None
              else np.asarray(sample_weight, dtype=float))

    best_t, best_cost = 0.5, float("inf")
    for t in np.unique(np.quantile(y_score, np.linspace(0.90, 0.9999, 60))):
        pred = y_score >= t
        fn = float(weight[(y_true == 1) & ~pred].sum())
        fp = float(weight[(y_true == 0) & pred].sum())
        cost = fn * cost_fn + fp * cost_fp
        if cost < best_cost:
            best_t, best_cost = float(t), cost
    return best_t, best_cost


EXPERIMENT = "aml_lgbm"

# The file, inside the registered model's artifact directory, that carries everything
# serving needs. Read back by services/model_serving/.../model_registry.py.
BUNDLE_ARTIFACT = "bundle.pkl"


def log_to_mlflow(bundle: dict, features: list[str], metrics: dict, params: dict,
                  tracking_uri: str) -> None:
    """
    Record the run so the retrain DAG can compare it against Production — and so that
    serving can LOAD it.

    The whole bundle goes in, not the bare estimator. `mlflow.lightgbm.log_model(model)`
    alone stores the trees and nothing else: no `encoders`, so every categorical code
    serving computes would be meaningless, and no `threshold`, so the decision boundary
    would be gone. The model would still return numbers — plausible, confident, wrong.
    A registry artifact you cannot serve from is not a registry artifact.

    The feature list is logged as a tag, so a consumer can check what the model expects
    BEFORE handing it a row. A 15-feature model loaded by 27-feature code is exactly the
    failure this closes.
    """
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(EXPERIMENT)

    with mlflow.start_run():
        mlflow.log_params(params)
        mlflow.log_metrics(metrics)
        mlflow.log_metric("decision_threshold", bundle["threshold"])
        mlflow.set_tag("feature_columns", json.dumps(features))
        mlflow.set_tag("n_features", len(features))

        # The lightgbm flavor keeps the model readable from the MLflow UI and by
        # anything that speaks pyfunc...
        mlflow.lightgbm.log_model(bundle["model"], artifact_path="model")

        # ...and the bundle sits beside it in the same artifact directory, so a single
        # registered version carries the model AND the transforms it was fitted with.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, BUNDLE_ARTIFACT)
            joblib.dump(bundle, path)
            mlflow.log_artifact(path, artifact_path="model")

    print(f"  logged run to MLflow experiment '{EXPERIMENT}' at {tracking_uri}")


def main() -> None:
    ap = argparse.ArgumentParser(description="LightGBM AML baseline")
    ap.add_argument("--end-time", default=None,
                    help="Load a complete window [start, end-time]. Default: ALL the data. "
                         "This used to default to '2022-09-05', which silently trained on 5 "
                         "days of 28 — a guard against OOM on the CSV path that quietly "
                         "applied to the lakehouse path too, where it is not needed "
                         "(--negative-rate bounds the memory instead). On --source csv you "
                         "still want a window: the whole file will not fit in pandas.")
    ap.add_argument("--out", default=str(C.PROJECT_ROOT / "artifacts" / "aml_lgbm.pkl"))
    ap.add_argument("--no-velocity", action="store_true",
                    help="Train on BASE_FEATURES only. Run it against the default on the "
                         "same --end-time to measure what the windowed features buy.")
    ap.add_argument("--source", choices=("gold", "csv"), default="gold",
                    help="'gold' trains on lakehouse.gold.transaction_features — the "
                         "features the batch pipeline wrote and the GX gate validated. "
                         "'csv' recomputes them in pandas; needed only where no catalog "
                         "is reachable, e.g. the Kaggle notebook.")
    ap.add_argument("--negative-rate", type=float, default=None,
                    help="Keep every laundering row and this fraction of the rest "
                         "(e.g. 0.05). Peak memory then follows what is KEPT, not what "
                         "exists — the only way this trains on the full dataset. The "
                         "calibrator undoes the resulting prior shift; metrics are "
                         "reweighted back to the true population. Gold source only.")
    ap.add_argument("--mlflow-uri", default=os.getenv("MLFLOW_TRACKING_URI"),
                    help="Log the run so the retrain DAG can compare it. Skipped when unset.")
    args = ap.parse_args()

    if args.negative_rate is not None and args.source != "gold":
        # The CSV path reads whole rows into pandas before anything can be dropped, so
        # sampling there saves nothing — the memory is already spent.
        ap.error("--negative-rate needs --source gold (it samples inside the Iceberg scan)")

    if args.source == "csv" and args.end_time is None:
        # 31.9M rows through pandas, with the velocity pass, needs ~37 GB. The lakehouse
        # path has no such limit: sampling happens inside the scan, so memory follows what
        # is KEPT, not what exists.
        ap.error("--source csv needs --end-time (the whole file will not fit in pandas); "
                 "use --source gold --negative-rate to train on everything")

    if args.no_velocity and args.source == "gold":
        # Gold carries the windowed columns; a "base only" run from gold would be a
        # different experiment than the CSV A/B it is meant to be compared against.
        ap.error("--no-velocity is a CSV-path A/B; pass --source csv")

    features = C.BASE_FEATURES if args.no_velocity else C.EDGE_FEATURES
    train, val, test, artifacts = build_dataset(end_time=args.end_time,
                                                with_velocity=not args.no_velocity,
                                                source=args.source,
                                                negative_rate=args.negative_rate)
    print(f"\n  {len(features)} features"
          f"{' (base only, no velocity)' if args.no_velocity else ''}")
    for name, d in (("train", train), ("val", val), ("test", test)):
        print(f"  {name:5} {len(d):>10,}  positives={int(d[C.TARGET].sum()):>6}"
              f"  rate={d[C.TARGET].mean():.4%}")

    Xtr, ytr = train[features], train[C.TARGET]
    Xva, yva = val[features], val[C.TARGET]
    Xte, yte = test[features], test[C.TARGET]

    model = lgb.LGBMClassifier(
        n_estimators=4000, learning_rate=0.05,
        # HEAVY regularisation. With ~1.3k positives among 5M rows, the default
        # (num_leaves=64, min_child_samples=20) carves leaves around individual
        # positives: val average-precision peaked at TREE 1 and then decayed.
        # Shallow, high-support, L2-penalised trees learn for hundreds of rounds
        # instead — measured on the 09/03 window: recall@1%FPR 0.216 -> 0.417.
        num_leaves=7, min_child_samples=5000, reg_lambda=100.0,
        # KNOWN DEFECT, NOT YET FIXED — the next person to tune this should start here.
        #
        # `min_child_samples` guards the ROW COUNT of a leaf. The quantity that actually
        # blows up is the leaf's summed HESSIAN, which is what LightGBM divides by:
        #
        #     leaf_value = learning_rate * -G / (H + reg_lambda)
        #
        # and `hessian_i = p_i(1 - p_i)` goes to ZERO as the model grows confident. On the
        # shipped 510-tree model, the worst leaf holds 2,818,382 rows and has H = 2.436 —
        # because 2.8M NEGATIVES had already been pushed to p ~ 1, each contributing a
        # gradient of ~1 (G = 2,806,194, more than all 21,082 positives x 50 could produce)
        # and a hessian of ~0. Its value: -1369.74, against a median leaf of 0.04.
        #
        # min_child_samples sees 2.8 million rows and is perfectly happy. It is guarding the
        # wrong number. The 18 leaves above |50| all sit in the first 18 trees and their
        # signs alternate: the model is OSCILLATING, slamming millions of rows from p~1 to
        # p~0 and back. reg_lambda=100 is working (lambda=0 would give -57,606) but is tiny
        # next to a G in the millions.
        #
        # It is a self-feeding loop: margin saturates -> hessian collapses -> the denominator
        # vanishes -> giant leaf -> more saturation. That saturation is also what forced
        # serving onto the margin scale (see services/.../inference_service.block_threshold).
        #
        # The brake is min_child_weight (= min_sum_hessian_in_leaf), and it is sitting at
        # LightGBM's default of 0.001, i.e. off. Any floor above ~3 forbids that leaf. Sweep
        # it in 1e3..1e4 and verify with booster.trees_to_dataframe(): no |value| above ~10,
        # and max |margin| well under 37, which is where float64 sigmoid saturates.
        min_child_weight=1e-3,
        subsample=0.8, colsample_bytree=0.8,
        # Raw neg/pos ratio here is ~4000, which saturates predictions; a capped
        # weight ranked strictly better in the sweep.
        scale_pos_weight=50.0,
        # LightGBM always appends the objective's default metric (binary_logloss)
        # to eval_set tracking, and early stopping fires as soon as ANY tracked
        # metric stalls. Weighted val logloss degrades immediately, which stopped
        # training after one tree. Pin the metric and use first_metric_only.
        metric="average_precision",
        n_jobs=-1, verbose=-1,
    )
    model.fit(
        Xtr, ytr,
        eval_set=[(Xva, yva)],
        eval_metric="average_precision",
        categorical_feature=CATEGORICAL_FEATURES,
        callbacks=[lgb.early_stopping(200, verbose=False, first_metric_only=True),
                   lgb.log_evaluation(0)],
    )
    print(f"\n  best_iteration = {model.best_iteration_}")

    # CALIBRATION. The raw score is not a probability anyone can act on: on this data it
    # never exceeds ~0.28, and a real mule reads 0.0136 — which is 45x the base rate and
    # looks like nothing. Isotonic on VAL, with the rows weighted back to the true class
    # balance, maps it onto a probability. That single step also undoes the two things
    # that skew the output: `scale_pos_weight`, and the negative downsampling that lets
    # this train at all. Everything after here — threshold, metrics, the number serving
    # shows an analyst — is on the calibrated scale.
    negative_rate = float(artifacts.get("negative_rate", 1.0))
    calibrator = Calibrator(negative_rate).fit(yva.to_numpy(), model.predict_proba(Xva)[:, 1])

    w_val = sample_weights(yva.to_numpy(), negative_rate)
    w_test = sample_weights(yte.to_numpy(), negative_rate)

    p_val = calibrator(model.predict_proba(Xva)[:, 1])
    print("\n[VAL] (early stopping + threshold selection)")
    print("  " + fraud_metrics(yva, p_val, sample_weight=w_val).summary().replace("\n", "\n  "))

    threshold, cost = pick_threshold(yva.to_numpy(), p_val, sample_weight=w_val)
    f1_val, f1_thr = best_minority_f1(yva.to_numpy(), p_val, sample_weight=w_val)
    print(f"\n  cost-optimal threshold (val) = {threshold:.6f}  expected_cost={cost:,.0f}")
    print(f"  best minority-F1 on val      = {f1_val:.4f} @ threshold {f1_thr:.6f}")
    if negative_rate < 1.0:
        print(f"  negatives downsampled to {negative_rate:.4%}; every metric above is "
              f"reweighted back to the true population")

    p_test = calibrator(model.predict_proba(Xte)[:, 1])
    print("\n[TEST] (touched once)")
    print("  " + fraud_metrics(yte, p_test, sample_weight=w_test).summary().replace("\n", "\n  "))
    # Threshold chosen on VAL, applied to TEST -> the honest minority-F1. The IBM
    # AML benchmark (NeurIPS 2023) reports this metric on HI-Medium: tabular MLP
    # ~24%, GIN 38.5%, GIN+EU 54.9%, PNA 68.1% (no GBT baseline published).
    print(f"  minority-F1 @ val threshold  = "
          f"{minority_f1(yte.to_numpy(), p_test, f1_thr, sample_weight=w_test):.4f}")

    imp = sorted(zip(features, model.feature_importances_),
                 key=lambda x: x[1], reverse=True)
    print("\n[top features]")
    for f, v in imp[:10]:
        print(f"    {v:7d}  {f}")

    # `calibrator` is not an optional extra: `threshold` is a point on the CALIBRATED
    # scale, so a serving process that scores with the raw model and compares against
    # this threshold is comparing two different quantities. They ship together or the
    # decision is nonsense.
    bundle = {"model": model, "threshold": threshold, "calibrator": calibrator,
              "feature_columns": list(features), **artifacts}

    if args.mlflow_uri:
        # VAL metrics gate promotion; TEST is reported once and never tuned against.
        val = fraud_metrics(yva, p_val, sample_weight=w_val)
        test = fraud_metrics(yte, p_test, sample_weight=w_test)
        log_to_mlflow(
            bundle, features,
            metrics={
                "pr_auc": val.pr_auc,                       # the promotion metric
                "roc_auc": val.roc_auc,
                "recall_at_1pct_fpr": val.recall_at_fpr,
                "minority_f1": f1_val,
                "test_pr_auc": test.pr_auc,
                "test_roc_auc": test.roc_auc,
                "test_recall_at_1pct_fpr": test.recall_at_fpr,
                "test_minority_f1": minority_f1(yte.to_numpy(), p_test, f1_thr,
                                                sample_weight=w_test),
                "train_positives": float(ytr.sum()),
                # The base rate of the POPULATION, not of the downsampled frame.
                "base_rate": test.base_rate,
            },
            params={
                "end_time": args.end_time,
                "best_iteration": model.best_iteration_,
                "num_leaves": model.num_leaves,
                "min_child_samples": model.min_child_samples,
                "reg_lambda": model.reg_lambda,
                "scale_pos_weight": model.scale_pos_weight,
                "n_features": len(features),
                "velocity": not args.no_velocity,
                # Which implementation of the feature definition produced this model.
                "feature_source": args.source,
                # Two runs at different rates are not comparable on raw probabilities;
                # they are on calibrated ones. Record it so a reviewer can tell.
                "negative_rate": negative_rate,
                "calibrated": True,
            },
            tracking_uri=args.mlflow_uri,
        )

    C.PROJECT_ROOT.joinpath("artifacts").mkdir(exist_ok=True)
    joblib.dump(bundle, args.out)
    print(f"\n  saved -> {args.out}")


if __name__ == "__main__":
    main()
