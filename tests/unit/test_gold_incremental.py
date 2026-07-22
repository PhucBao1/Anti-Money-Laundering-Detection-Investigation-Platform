"""
Incremental gold must equal full recompute, row for row.

The incremental path trades a full-history scan for state-plus-one-day. That is only
allowed if it produces the SAME features. This replays a multi-day frame one day at a
time — maintaining the account state exactly as production does — and asserts every
feature matches `transaction_features(whole_frame)`.

The frame is built to exercise the parts that make incremental hard:
  * an account that sends on several days (cumulative offset must carry across days),
  * a transaction just after midnight whose one-hour velocity window reaches back into
    the previous day (the cross-midnight context rows),
  * two transactions in the same 5-minute bucket (neither may see the other).
"""
from datetime import datetime, timedelta

import pytest
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql import types as T

from pipelines.spark.gold_features import account_features, transaction_features
from pipelines.spark.gold_incremental import day_features, merge_state
from pipelines.spark.velocity import VELOCITY_FEATURES

FEATURE_COLS = [
    "log_paid", "log_recv", "amt_ratio", "same_currency", "cross_bank", "self_loop",
    "hour", "dow", "src_outdeg", "dst_indeg", "src_amt_cum", "dst_amt_cum",
] + VELOCITY_FEATURES

SCHEMA = T.StructType([
    T.StructField("transaction_id", T.StringType()),
    T.StructField("event_time", T.TimestampType()),
    T.StructField("from_bank", T.StringType()),
    T.StructField("from_account", T.StringType()),
    T.StructField("to_bank", T.StringType()),
    T.StructField("to_account", T.StringType()),
    T.StructField("src_node", T.StringType()),
    T.StructField("dst_node", T.StringType()),
    T.StructField("amount_paid", T.DoubleType()),
    T.StructField("pay_currency", T.StringType()),
    T.StructField("amount_received", T.DoubleType()),
    T.StructField("recv_currency", T.StringType()),
    T.StructField("payment_format", T.StringType()),
    T.StructField("is_laundering", T.BooleanType()),
])


@pytest.fixture(scope="module")
def spark():
    s = (SparkSession.builder.master("local[2]").appName("test_gold_incremental")
         .config("spark.sql.shuffle.partitions", "2")
         .config("spark.ui.enabled", "false").getOrCreate())
    yield s
    s.stop()


def _row(tid, when, src_bank, src_acc, dst_bank, dst_acc, paid):
    return (tid, when, src_bank, src_acc, dst_bank, dst_acc,
            f"{src_bank}_{src_acc}", f"{dst_bank}_{dst_acc}",
            float(paid), "US Dollar", float(paid), "US Dollar", "ach", False)


@pytest.fixture(scope="module")
def frame(spark):
    d1 = datetime(2022, 9, 1)
    d2 = datetime(2022, 9, 2)
    d3 = datetime(2022, 9, 3)
    rows = [
        # Day 1: account A sends twice (builds A's opening balance for day 2).
        _row("t01", d1 + timedelta(hours=9), "10", "A", "20", "X", 100.0),
        _row("t02", d1 + timedelta(hours=10), "10", "A", "20", "Y", 200.0),
        _row("t03", d1 + timedelta(hours=23, minutes=45), "10", "A", "30", "Z", 50.0),
        # Day 2: A sends at 00:30 — its velocity window reaches into day 1's 23:45 row,
        # and its cumulative degree must include all three of day 1's sends.
        _row("t04", d2 + timedelta(minutes=30), "10", "A", "20", "X", 300.0),
        _row("t05", d2 + timedelta(minutes=32), "10", "A", "20", "W", 400.0),  # same bucket-ish
        _row("t06", d2 + timedelta(hours=12), "11", "B", "20", "X", 500.0),    # B receives-only history
        # Day 3: X has been a pure receiver; now it sends. dst/src state both matter.
        _row("t07", d3 + timedelta(hours=8), "20", "X", "10", "A", 600.0),
        _row("t08", d3 + timedelta(hours=8, minutes=1), "20", "X", "10", "A", 600.0),  # same bucket
    ]
    return spark.createDataFrame(rows, SCHEMA)


def _sorted(df, columns):
    return df.select("transaction_id", *columns).orderBy("transaction_id").collect()


def test_incremental_equals_full_recompute(spark, frame):
    full = _sorted(transaction_features(frame), FEATURE_COLS)

    days = [datetime(2022, 9, 1), datetime(2022, 9, 2), datetime(2022, 9, 3)]
    opening = None
    incremental = []
    for day in days:
        incremental.extend(_sorted(day_features(frame, day, opening), FEATURE_COLS))

        start = day
        day_rows = frame.filter((F.col("event_time") >= F.lit(start))
                                & (F.col("event_time") < F.lit(start + timedelta(days=1))))
        opening = merge_state(opening, day_rows)
        # Break the lineage each day, exactly as the persisted state table does — the
        # opening for day D+1 is a stored table, not a recomputation of every prior day.
        opening = spark.createDataFrame(opening.collect(), opening.schema)

    incremental.sort(key=lambda r: r["transaction_id"])

    assert len(incremental) == len(full)
    mismatches = []
    for got, want in zip(incremental, full):
        assert got["transaction_id"] == want["transaction_id"]
        for col in FEATURE_COLS:
            a, b = got[col], want[col]
            if abs(float(a) - float(b)) > 1e-9:
                mismatches.append((want["transaction_id"], col, b, a))

    assert not mismatches, f"{len(mismatches)} feature mismatches: {mismatches[:8]}"


def test_the_state_carries_additive_fields_exactly(spark, frame):
    """The four cumulative fields the model reads must match a from-scratch aggregate."""
    days = [datetime(2022, 9, 1), datetime(2022, 9, 2), datetime(2022, 9, 3)]
    opening = None
    for day in days:
        day_rows = frame.filter((F.col("event_time") >= F.lit(day))
                                & (F.col("event_time") < F.lit(day + timedelta(days=1))))
        state = merge_state(opening, day_rows)
        opening = spark.createDataFrame(state.collect(), state.schema)

    incremental = {r["account"]: r for r in opening.collect()}
    full = {r["account"]: r for r in account_features(frame).collect()}

    assert set(incremental) == set(full)
    for account, want in full.items():
        got = incremental[account]
        for col in ("out_degree", "in_degree"):
            assert got[col] == want[col], (account, col, want[col], got[col])
        for col in ("out_amount", "in_amount"):
            assert abs(got[col] - want[col]) < 1e-6, (account, col, want[col], got[col])
