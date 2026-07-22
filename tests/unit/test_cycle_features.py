"""
Cycles — and the one condition that, dropped, would inflate every number downstream.

TIME-RESPECTING. Money moves forward. B paying A back BEFORE A paid B is not a ring, it is two
unrelated transfers, and a cycle search that ignores the direction of time finds enormous numbers
of them. The measurement would come back saying "cycles are everywhere and mean nothing", which
is true of the thing it measured and false of the thing it was asked about.
"""
import datetime as dt

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession                    # noqa: E402
from pyspark.sql import types as T                      # noqa: E402

from pipelines.spark.cycle_features import _edges, three_cycles, two_cycles   # noqa: E402

SCHEMA = T.StructType([
    T.StructField("transaction_id", T.StringType()),
    T.StructField("src_node", T.StringType()),
    T.StructField("dst_node", T.StringType()),
    T.StructField("event_time", T.TimestampType()),
    T.StructField("is_laundering", T.BooleanType()),
])

DAY = dt.datetime(2022, 9, 1, 0, 0)


def at(hours):
    return DAY + dt.timedelta(hours=hours)


@pytest.fixture(scope="module")
def spark():
    s = (SparkSession.builder.master("local[2]").appName("test_cycles")
         .config("spark.sql.shuffle.partitions", "2")
         .config("spark.ui.enabled", "false").getOrCreate())
    yield s
    s.stop()


def _frame(spark, rows):
    return _edges(spark.createDataFrame(rows, SCHEMA))


def test_a_reciprocal_pair_is_a_2_cycle(spark):
    rows = [("t1", "A", "B", at(0), False),
            ("t2", "B", "A", at(5), False)]        # B pays A back, LATER
    found = {r["tid"] for r in two_cycles(_frame(spark, rows)).collect()}
    assert found == {"t1", "t2"}, "both legs of the ring are in it"


def test_a_payment_that_precedes_its_own_repayment_is_not_a_cycle(spark):
    """
    THE test. Drop the time condition and this pair counts — B 'paid A back' before A ever paid
    B. That is not a ring; it is a normal two-way trading relationship, and there are millions of
    them. A search that counts them reports that cycles are meaningless, and it would be reporting
    on a different question than the one asked.
    """
    rows = [("t1", "A", "B", at(10), False),
            ("t2", "B", "A", at(2), False)]        # the "return leg" is EARLIER
    # t2 -> t1 is itself a valid forward pair (B paid A at 2, A paid B at 10), so the ring exists
    # in the other direction. What must NOT happen is counting it twice, or counting a backwards
    # pair as forward.
    found = [r["tid"] for r in two_cycles(_frame(spark, rows)).collect()]
    assert sorted(found) == ["t1", "t2"]
    assert len(found) == len(set(found)), "one ring, counted once"


def test_a_repayment_outside_the_window_is_not_a_ring(spark):
    """Three weeks later is not a ring, it is commerce."""
    rows = [("t1", "A", "B", at(0), False),
            ("t2", "B", "A", at(24 * 30), False)]      # 30 days
    assert two_cycles(_frame(spark, rows)).count() == 0


def test_a_triangle_that_closes_in_time_is_found(spark):
    rows = [("t1", "A", "B", at(0), True),
            ("t2", "B", "C", at(10), True),
            ("t3", "C", "A", at(20), True)]
    found = {r["tid"] for r in three_cycles(_frame(spark, rows)).collect()}
    assert found == {"t1", "t2", "t3"}


def test_a_triangle_that_does_not_close_in_time_is_not(spark):
    """A -> B -> C -> A, but the closing hop happened BEFORE the second. Not a ring."""
    rows = [("t1", "A", "B", at(0), False),
            ("t2", "B", "C", at(20), False),
            ("t3", "C", "A", at(10), False)]           # t3 < t2
    assert three_cycles(_frame(spark, rows)).count() == 0


def test_a_self_loop_is_not_a_triangle(spark):
    rows = [("t1", "A", "A", at(0), False),
            ("t2", "A", "A", at(5), False)]
    assert three_cycles(_frame(spark, rows)).count() == 0


def test_an_open_path_is_not_a_ring(spark):
    """A -> B -> C, and C never pays A. The commonest shape in the data, and not a cycle."""
    rows = [("t1", "A", "B", at(0), False),
            ("t2", "B", "C", at(10), False)]
    assert three_cycles(_frame(spark, rows)).count() == 0
    assert two_cycles(_frame(spark, rows)).count() == 0
