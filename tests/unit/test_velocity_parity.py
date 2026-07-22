"""
The pandas and Spark velocity implementations must agree, row for row.

`ml/aml/velocity.py` builds the training frame from the CSV; `pipelines/spark/
velocity.py` builds `gold.transaction_features` from the lakehouse. Both claim to
reproduce Flink's HOP grid. Two implementations of one definition is how train/serve
skew starts, and it starts silently: each side looks correct read alone.

The random frame is the point. Hand-picked rows exercise the cases the author thought
of; a few hundred random transactions over a handful of accounts exercise bucket
boundaries, ties inside a bucket, accounts that only receive, and windows that expire
mid-burst — all at once.
"""
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from pyspark.sql import SparkSession
from pyspark.sql import types as T

from ml.aml.velocity import VELOCITY_FEATURES
from ml.aml.velocity import add_velocity_features as pandas_velocity
from pipelines.spark.velocity import add_velocity_features as spark_velocity
from pipelines.spark.velocity import VELOCITY_FEATURES as SPARK_VELOCITY_FEATURES

BASE = datetime(2022, 9, 1)
N_ROWS = 400
N_ACCOUNTS = 9


@pytest.fixture(scope="module")
def spark():
    session = (SparkSession.builder.master("local[2]").appName("test_velocity_parity")
               .config("spark.sql.shuffle.partitions", "2")
               .config("spark.ui.enabled", "false").getOrCreate())
    yield session
    session.stop()


@pytest.fixture(scope="module")
def frame():
    rng = np.random.default_rng(7)
    # Minutes, not seconds: the source timestamps are minute-resolution, so ties
    # inside a 5-minute bucket are the common case, not an edge case.
    minutes = np.sort(rng.integers(0, 240, size=N_ROWS))
    src = rng.integers(0, N_ACCOUNTS, size=N_ROWS)
    dst = (src + rng.integers(1, N_ACCOUNTS, size=N_ROWS)) % N_ACCOUNTS

    df = pd.DataFrame({
        "src": src.astype("int64"),
        "dst": dst.astype("int64"),
        # Banks deliberately collide across accounts: cross_bank_ratio and
        # distinct_banks must key on the bank, not on the counterparty.
        "from_bank": (src % 3).astype("int64"),
        "to_bank": (dst % 3).astype("int64"),
        "amount_paid": np.round(rng.lognormal(8, 2, size=N_ROWS), 2),
    })
    df["amount_received"] = df["amount_paid"]
    df["timestamp"] = [BASE + timedelta(minutes=int(m)) for m in minutes]
    df["transaction_id"] = [f"t{i:04d}" for i in range(N_ROWS)]
    # The canonical point-in-time order, the same one gold_features.py sorts by.
    return df.sort_values(["timestamp", "transaction_id"], kind="stable").reset_index(drop=True)


SCHEMA = T.StructType([
    T.StructField("src_node", T.StringType()),
    T.StructField("dst_node", T.StringType()),
    T.StructField("from_bank", T.StringType()),
    T.StructField("to_bank", T.StringType()),
    T.StructField("amount_paid", T.DoubleType()),
    T.StructField("amount_received", T.DoubleType()),
    T.StructField("event_time", T.TimestampType()),
    T.StructField("transaction_id", T.StringType()),
])


def test_the_two_modules_name_the_same_twelve_features():
    assert SPARK_VELOCITY_FEATURES == VELOCITY_FEATURES


def test_spark_matches_pandas_row_for_row(spark, frame):
    expected = pandas_velocity(frame.copy())

    rows = [(str(r.src), str(r.dst), str(r.from_bank), str(r.to_bank),
             float(r.amount_paid), float(r.amount_received),
             r.timestamp.to_pydatetime(), r.transaction_id)
            for r in frame.itertuples()]
    actual = (spark_velocity(spark.createDataFrame(rows, SCHEMA))
              .toPandas()
              .sort_values(["event_time", "transaction_id"], kind="stable")
              .reset_index(drop=True))

    # Two implementations agreeing on twelve columns of zeros would prove nothing.
    assert expected["tx_count_1h"].max() >= 5
    assert expected["distinct_receivers_1h"].max() >= 3
    assert 0 < expected["cross_bank_ratio_1h"].max() <= 1
    assert expected["tx_count_in_1h"].max() >= 5

    mismatches = []
    for column in VELOCITY_FEATURES:
        difference = np.abs(actual[column].astype(float) - expected[column].astype(float))
        bad = np.flatnonzero(difference > 1e-6)
        for i in bad[:3]:
            mismatches.append((column, int(i), float(expected[column][i]), float(actual[column][i])))

    assert not mismatches, f"{len(mismatches)} mismatches: {mismatches[:6]}"


def test_the_window_really_excludes_the_current_bucket(spark, frame):
    """
    A regression guard for the one thing rangeBetween(-12, -1) buys. If the frame
    were rangeBetween(-12, 0), every row would see its own five minutes — a burst the
    scoring path cannot observe — and the parity test above would still pass only if
    pandas made the same mistake.
    """
    result = spark_velocity(spark.createDataFrame(
        [("1", "2", "10", "20", 100.0, 100.0, BASE, "a"),
         ("1", "3", "10", "20", 200.0, 200.0, BASE + timedelta(minutes=1), "b")],
        SCHEMA)).toPandas().set_index("transaction_id")

    # Both rows sit in the bucket starting 00:00; neither may see the other.
    assert result.loc["b", "tx_count_1h"] == 0.0
    assert result.loc["b", "total_amount_1h"] == 0.0
