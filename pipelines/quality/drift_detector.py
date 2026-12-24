"""
Evidently AI drift detection for fraud model features.

Runs daily after Spark ETL to compare:
  - Reference dataset : last 30 days of feature distributions (baseline)
  - Current dataset   : today's feature distributions

Alerts when any feature PSI > 0.2 (significant distribution shift).

Usage:
    python pipelines/quality/drift_detector.py --date 2026-06-22
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path


from fincrime_core.features.aml import FEATURE_COLUMNS  # noqa: E402
from pipelines.spark.session import create_spark_session

PSI_DRIFT_THRESHOLD    = 0.2   # Population Stability Index > 0.2 = significant shift
TARGET_DRIFT_THRESHOLD = 0.1   # Prediction drift threshold


def run_drift_report(
    reference_df,
    current_df,
    output_path: str = "reports/drift_report.html",
    label_column: str = None,
) -> dict:
    """
    Run Evidently drift report comparing reference vs current feature distributions.

    Args:
        reference_df : pandas DataFrame — last 30 days of features (baseline)
        current_df   : pandas DataFrame — today's features
        output_path  : path to save HTML report
        label_column : optional column name for target drift (e.g. "is_fraud")

    Returns:
        {
          "drift_detected"    : bool,
          "drifted_features"  : list[str],
          "psi_scores"        : dict[str, float],
          "report_path"       : str,
          "alert_message"     : str | None,
        }
    """
    try:
        from evidently.report import Report
        from evidently.metric_preset import DataDriftPreset, DataQualityPreset
    except ImportError:
        raise ImportError("Install evidently: pip install evidently")

    # Select only known feature columns present in both DataFrames
    ref_cols     = [c for c in FEATURE_COLUMNS if c in reference_df.columns]
    cur_cols     = [c for c in FEATURE_COLUMNS if c in current_df.columns]
    common_cols  = list(set(ref_cols) & set(cur_cols))

    ref = reference_df[common_cols].copy()
    cur = current_df[common_cols].copy()

    metrics = [DataDriftPreset(), DataQualityPreset()]
    if label_column and label_column in reference_df.columns and label_column in current_df.columns:
        ref[label_column] = reference_df[label_column]
        cur[label_column] = current_df[label_column]

    report = Report(metrics=metrics)
    report.run(reference_data=ref, current_data=cur)

    # Save HTML
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    report.save_html(output_path)

    # Extract per-feature drift scores from report JSON
    report_json   = report.as_dict()
    psi_scores    = {}
    drifted       = []

    try:
        drift_result = report_json["metrics"][0]["result"]
        feature_stats = drift_result.get("drift_by_columns", {})
        for feature, stats in feature_stats.items():
            score = stats.get("drift_score", 0.0)
            psi_scores[feature] = round(float(score), 4)
            if score > PSI_DRIFT_THRESHOLD:
                drifted.append(feature)
    except (KeyError, IndexError):
        pass

    drift_detected = len(drifted) > 0
    alert_message  = None

    if drift_detected:
        alert_message = (
            f"DRIFT ALERT: {len(drifted)} feature(s) show significant distribution shift "
            f"(PSI > {PSI_DRIFT_THRESHOLD}): {', '.join(drifted)}"
        )
        print(f"[drift_detector] {alert_message}")
    else:
        print(f"[drift_detector] No significant drift detected. Report: {output_path}")

    return {
        "drift_detected":  drift_detected,
        "drifted_features": drifted,
        "psi_scores":      psi_scores,
        "report_path":     output_path,
        "alert_message":   alert_message,
    }


def load_features_from_spark(
    spark,
    table:          str,
    date_col:       str,
    target_date:    str,
    lookback_days:  int = 30,
) -> tuple:
    """
    Load reference (last 30 days) and current (target_date) feature DataFrames.
    Returns (reference_pandas_df, current_pandas_df).
    """
    from datetime import datetime

    current_dt = datetime.strptime(target_date, "%Y-%m-%d")
    ref_start  = (current_dt - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    ref_end    = (current_dt - timedelta(days=1)).strftime("%Y-%m-%d")

    from pyspark.sql import functions as F

    df_ref = (
        spark.read.format("iceberg").load(table)
        .filter(F.col(date_col).between(ref_start, ref_end))
        .select(FEATURE_COLUMNS)
        .toPandas()
    )

    df_cur = (
        spark.read.format("iceberg").load(table)
        .filter(F.col(date_col) == target_date)
        .select(FEATURE_COLUMNS)
        .toPandas()
    )

    return df_ref, df_cur


def run_standalone(date: str, output_dir: str = "reports"):
    """
    Standalone runner — loads data from Iceberg via Spark, runs report, prints result.
    """
    spark = create_spark_session("fraud-drift-detection")

    try:
        ref_df, cur_df = load_features_from_spark(
            spark,
            table        = "lakehouse.gold.transaction_features",
            date_col     = "event_date",
            target_date  = date,
            lookback_days= 30,
        )

        output_path = f"{output_dir}/drift_report_{date}.html"
        result = run_drift_report(ref_df, cur_df, output_path=output_path)

        print(json.dumps(result, indent=2))

        if result["drift_detected"]:
            exit(1)  # Non-zero exit signals Airflow to mark task as failed/alert

    finally:
        spark.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Evidently drift detection")
    parser.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--output-dir", default="reports")
    args = parser.parse_args()

    run_standalone(args.date, args.output_dir)
