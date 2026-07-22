"""
Daily reconciliation Spark job.
Compares model decisions vs confirmed fraud labels to compute:
  TRUE_POSITIVE  : BLOCK + is_fraud=1 (caught real fraud)
  FALSE_POSITIVE : BLOCK + is_fraud=0 (blocked legit transaction)
  FALSE_NEGATIVE : APPROVE + is_fraud=1 (missed fraud)
  TRUE_NEGATIVE  : APPROVE + is_fraud=0 (correctly approved)

Writes results to lakehouse.gold_analytics.reconciliation_daily.
Triggered by Airflow DAG daily_recon at 01:00 UTC each day.
"""

import sys
from datetime import datetime, timedelta

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.functions import col, when

# Single catalog source of truth — pipelines/spark/session.py configures
# `lakehouse` as the JDBC (postgres-catalog) Iceberg catalog. Previously this
# job defined its own session pointing `lakehouse` at a REST endpoint
# (rest:8181), so it read/wrote a DIFFERENT catalog backend than
# bronze_to_silver / gold_features / Feast / the GX gate. Now all share one.
from pipelines.spark.session import create_spark_session


def run_reconciliation(spark: SparkSession, process_date: str) -> dict:
    """
    Reconcile model decisions against confirmed fraud labels for process_date.

    Args:
        spark        : SparkSession
        process_date : "YYYY-MM-DD" — date to reconcile

    Returns:
        dict with TP/FP/FN/TN counts and derived metrics.
    """
    print(f"Running reconciliation for {process_date}")

    # Model decisions for the day (written by scoring-api audit trail → Kafka → Iceberg)
    decisions = (
        spark.read.format("iceberg")
        .load("lakehouse.gold_analytics.model_decisions")
        .filter(F.col("decided_date") == process_date)
        .select("transaction_id", "decision", "risk_score", "fraud_type", "ensemble_mode")
    )

    # Confirmed fraud labels from Silver layer (ground truth)
    confirmed = (
        spark.read.format("iceberg")
        .load("lakehouse.silver.transactions")
        .filter(F.col("event_date") == process_date)
        .select("transaction_id", "is_fraud", "amount_ngn", "payment_channel")
    )

    # Left join: keep all decisions, attach ground truth label if available
    reconciled = (
        decisions
        .join(confirmed, "transaction_id", "left")
        .withColumn(
            "outcome",
            when((col("decision") == "BLOCK")   & (col("is_fraud") == 1), "TRUE_POSITIVE")
            .when((col("decision") == "BLOCK")   & (col("is_fraud") == 0), "FALSE_POSITIVE")
            .when((col("decision") == "APPROVE") & (col("is_fraud") == 1), "FALSE_NEGATIVE")
            .when((col("decision") == "APPROVE") & (col("is_fraud") == 0), "TRUE_NEGATIVE")
            .otherwise("UNKNOWN")
        )
        .withColumn("process_date",   F.lit(process_date))
        .withColumn("reconciled_at",  F.current_timestamp())
    )

    reconciled.writeTo("lakehouse.gold_analytics.reconciliation_daily").append()

    # Summary metrics for logging / Airflow XCom
    outcome_counts = (
        reconciled.groupBy("outcome").count().collect()
    )
    counts = {row["outcome"]: row["count"] for row in outcome_counts}

    tp = counts.get("TRUE_POSITIVE",  0)
    fp = counts.get("FALSE_POSITIVE", 0)
    fn = counts.get("FALSE_NEGATIVE", 0)
    tn = counts.get("TRUE_NEGATIVE",  0)

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall    = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1        = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0

    summary = {
        "process_date":      process_date,
        "true_positives":    tp,
        "false_positives":   fp,
        "false_negatives":   fn,
        "true_negatives":    tn,
        "precision":         round(precision, 4),
        "recall":            round(recall,    4),
        "f1_score":          round(f1,        4),
        "false_positive_rate": round(fp / (fp + tn) if (fp + tn) > 0 else 0.0, 4),
        "total_decisions":   tp + fp + fn + tn,
    }

    print(f"  TP={tp}  FP={fp}  FN={fn}  TN={tn}")
    print(f"  Precision={precision:.4f}  Recall={recall:.4f}  F1={f1:.4f}")
    return summary


if __name__ == "__main__":
    process_date = sys.argv[1] if len(sys.argv) > 1 else (
        datetime.now() - timedelta(days=1)
    ).strftime("%Y-%m-%d")

    spark = create_spark_session()
    try:
        summary = run_reconciliation(spark, process_date)
        print(f"Done: {summary}")
    finally:
        spark.stop()
