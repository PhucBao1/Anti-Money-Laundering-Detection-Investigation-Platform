"""
Point-in-time correctness of the gold Spark features.

The one property that matters: a transaction's features must be computable from
rows that happened STRICTLY BEFORE it. If they are not, the offline training set
carries information that production cannot have at scoring time, and every metric
measured on it is fiction.

These run on a local Spark session with plain DataFrames — no Iceberg, no MinIO —
because the feature logic lives in pure functions.
"""
import math
from datetime import datetime

import pytest
from pyspark.sql import SparkSession

from pipelines.spark.bronze_to_silver import to_silver
from pipelines.spark.gold_features import account_features, transaction_features

BRONZE_COLUMNS = ["transaction_id", "event_time", "from_bank", "from_account",
                  "to_bank", "to_account", "amount_paid", "pay_currency",
                  "amount_received", "recv_currency", "payment_format", "is_laundering"]


@pytest.fixture(scope="module")
def spark():
    s = (SparkSession.builder.master("local[2]").appName("test_gold")
         .config("spark.sql.shuffle.partitions", "2")
         .config("spark.ui.enabled", "false").getOrCreate())
    yield s
    s.stop()


def row(tid, minute, src_bank, src_acc, dst_bank, dst_acc, paid, recv=None, fmt="ACH", lau=False):
    return (tid, datetime(2022, 9, 1, 0, minute), src_bank, src_acc, dst_bank, dst_acc,
            float(paid), "US Dollar", float(recv if recv is not None else paid),
            "US Dollar", fmt, lau)


def bronze(spark, rows):
    return spark.createDataFrame(rows, BRONZE_COLUMNS)


def test_node_id_combines_bank_and_account(spark):
    # Account "111" at bank "01" and at bank "02" are DIFFERENT accounts.
    df = to_silver(bronze(spark, [row("a", 1, "01", "111", "02", "222", 10)])).collect()[0]
    assert df["src_node"] == "01_111"
    assert df["dst_node"] == "02_222"


def test_silver_drops_contract_violations(spark):
    rows = [
        row("ok", 1, "01", "111", "02", "222", 10),
        row("zero_amount", 2, "01", "111", "02", "222", 0),
        row("bad_format", 3, "01", "111", "02", "222", 10, fmt="Carrier Pigeon"),
    ]
    kept = {r["transaction_id"] for r in to_silver(bronze(spark, rows)).collect()}
    assert kept == {"ok"}


def test_silver_deduplicates_on_transaction_id(spark):
    # Kafka is at-least-once: the same deterministic id can arrive twice.
    dup = row("same", 1, "01", "111", "02", "222", 10)
    assert to_silver(bronze(spark, [dup, dup])).count() == 1


def test_first_transaction_of_an_account_has_zero_history(spark):
    silver = to_silver(bronze(spark, [row("a", 1, "01", "111", "02", "222", 100)]))
    f = transaction_features(silver).collect()[0]

    # Not null, and not counting itself. log1p(0) == 0.
    assert f["src_outdeg"] == 0
    assert f["src_amt_cum"] == 0.0
    assert f["dst_indeg"] == 0
    assert f["dst_amt_cum"] == 0.0


def test_cumulative_features_exclude_the_current_row(spark):
    rows = [
        row("t1", 1, "01", "111", "02", "222", 100),
        row("t2", 2, "01", "111", "02", "222", 200),
        row("t3", 3, "01", "111", "02", "222", 400),
    ]
    silver = to_silver(bronze(spark, rows))
    got = {f["transaction_id"]: f for f in transaction_features(silver).collect()}

    # t3 sees t1 and t2 only: degree 2, amount 300 — NOT 3 and 700.
    assert got["t1"]["src_outdeg"] == 0
    assert got["t2"]["src_outdeg"] == 1
    assert got["t3"]["src_outdeg"] == 2
    assert got["t1"]["src_amt_cum"] == pytest.approx(math.log1p(0))
    assert got["t2"]["src_amt_cum"] == pytest.approx(math.log1p(100))
    assert got["t3"]["src_amt_cum"] == pytest.approx(math.log1p(300))


def test_history_is_per_account_not_global(spark):
    rows = [
        row("t1", 1, "01", "AAA", "02", "222", 100),
        row("t2", 2, "01", "BBB", "02", "222", 999),   # different sender
        row("t3", 3, "01", "AAA", "02", "222", 50),
    ]
    silver = to_silver(bronze(spark, rows))
    got = {f["transaction_id"]: f for f in transaction_features(silver).collect()}

    # AAA's history is t1 alone; BBB's 999 must not leak into it.
    assert got["t3"]["src_outdeg"] == 1
    assert got["t3"]["src_amt_cum"] == pytest.approx(math.log1p(100))
    assert got["t2"]["src_outdeg"] == 0


def test_dow_uses_the_pandas_convention(spark):
    silver = to_silver(bronze(spark, [row("a", 1, "01", "111", "02", "222", 10)]))
    assert transaction_features(silver).collect()[0]["dow"] == 3


def test_amt_ratio_is_paid_over_received(spark):
    # Not the other way round: ml/aml/data.py trains on paid / (received + 1e-6).
    silver = to_silver(bronze(spark, [row("a", 1, "01", "111", "02", "222", 100, recv=50)]))
    assert transaction_features(silver).collect()[0]["amt_ratio"] == pytest.approx(2.0, rel=1e-6)


def test_no_label_derived_column_is_emitted(spark):
    silver = to_silver(bronze(spark, [row("a", 1, "01", "111", "02", "222", 10, lau=True)]))
    columns = set(transaction_features(silver).columns)

    # Any per-account aggregate of is_laundering is target leakage. The label may
    # ride along as the training target, but nothing may be DERIVED from it.
    assert not {c for c in columns if "fraud_rate" in c or "laundering_rate" in c}


def test_ties_on_event_time_are_ordered_deterministically(spark):
    # Identical but for the amount, which is the first differing field in ID_FIELDS.
    rows = [row("second", 5, "01", "111", "02", "222", 20),
            row("first", 5, "01", "111", "02", "222", 10)]
    silver = to_silver(bronze(spark, rows))

    runs = [{f["transaction_id"]: f["src_amt_cum"] for f in transaction_features(silver).collect()}
            for _ in range(3)]
    assert runs[0] == runs[1] == runs[2], "same input must give the same features"

    # Ordered by amount_paid: 10 before 20. So the 20 sees the 10 as its history.
    assert runs[0]["first"] == pytest.approx(math.log1p(0))
    assert runs[0]["second"] == pytest.approx(math.log1p(10))


def test_account_features_keep_receive_only_accounts(spark):
    # A pure sink (never sends) is exactly what a laundering funnel looks like;
    # an inner join between the send and receive aggregates would delete it.
    silver = to_silver(bronze(spark, [row("a", 1, "01", "111", "02", "222", 100)]))
    got = {r["account"]: r for r in account_features(silver).collect()}

    assert set(got) == {"01_111", "02_222"}
    assert got["02_222"]["out_degree"] == 0
    assert got["02_222"]["in_degree"] == 1
    assert got["02_222"]["in_amount"] == 100.0

def test_silver_drops_the_bronze_provenance_columns(spark):
    """
    Bronze carries kafka_partition / kafka_offset / ingest_time so an investigator can
    trace a row back to the record that produced it. Silver is the contract-conformant
    copy and must not: `MERGE ... INSERT *` matches source columns to target columns,
    so an extra column there fails the merge at runtime, in production, on a schedule.
    """
    from datetime import timezone
    from pipelines.spark.bronze_to_silver import SILVER_COLUMNS

    row_with_provenance = row("a", 1, "01", "111", "02", "222", 100) + (
        3, 4821, datetime(2022, 9, 1, 0, 1, tzinfo=timezone.utc))
    bronze_df = spark.createDataFrame(
        [row_with_provenance],
        BRONZE_COLUMNS + ["kafka_partition", "kafka_offset", "ingest_time"])

    silver = to_silver(bronze_df)
    assert silver.columns == SILVER_COLUMNS
