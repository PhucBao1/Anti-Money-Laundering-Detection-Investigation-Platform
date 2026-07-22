"""
The adjacency table, and the query shape it exists to make prunable.

`gold.transaction_features` is partitioned by days(event_time), and the investigation API asked
it `src_node IN (...) OR dst_node IN (...)`. Iceberg pruned nothing — not for want of a node
partition, but because of the OR. A file is skippable only when EVERY branch of the predicate
rules it out, and an OR across two DIFFERENT columns never can: a file whose src_node range
excludes the account may still hold a row whose dst_node matches.

So every hop read all 28 daily partitions, 31.9M rows, 2.3 GB from object storage. A 2-hop
neighbourhood scanned the lakehouse twice, and no amount of tuning could have changed that,
because the QUERY SHAPE forbade it.

These tests pin the fix: one row per endpoint, one column to filter on.
"""
import datetime as dt

import pytest

pytest.importorskip("pyspark")

from pyspark.sql import SparkSession                       # noqa: E402
from pyspark.sql import types as T                         # noqa: E402

from pipelines.spark.account_edges import BUCKETS, account_edges   # noqa: E402

SCHEMA = T.StructType([
    T.StructField("transaction_id", T.StringType()),
    T.StructField("event_time", T.TimestampType()),
    T.StructField("src_node", T.StringType()),
    T.StructField("dst_node", T.StringType()),
    T.StructField("log_paid", T.DoubleType()),
    T.StructField("payment_format", T.StringType()),
    T.StructField("pay_currency", T.StringType()),
    T.StructField("is_laundering", T.BooleanType()),
])


@pytest.fixture(scope="module")
def spark():
    s = (SparkSession.builder.master("local[2]").appName("test_account_edges")
         .config("spark.sql.shuffle.partitions", "2")
         .config("spark.ui.enabled", "false").getOrCreate())
    yield s
    s.stop()


@pytest.fixture
def features(spark):
    """A mule: 66_MULE pays three accounts and is paid by two."""
    when = dt.datetime(2022, 9, 1, 3, 0)
    rows = [
        ("t1", when, "66_MULE", "10_SHOP", 9.0, "wire", "US Dollar", False),
        ("t2", when, "66_MULE", "20_SHOP", 9.1, "wire", "US Dollar", True),
        ("t3", when, "66_MULE", "30_SHOP", 9.2, "wire", "US Dollar", False),
        ("t4", when, "77_FEEDER", "66_MULE", 9.3, "wire", "US Dollar", True),
        ("t5", when, "88_FEEDER", "66_MULE", 9.4, "wire", "US Dollar", False),
        ("t6", when, "10_SHOP", "20_SHOP", 5.0, "wire", "US Dollar", False),
    ]
    return spark.createDataFrame(rows, SCHEMA)


def test_every_transfer_appears_once_per_endpoint(features):
    """
    Twice as many rows, and that is the entire trade. 63.8M instead of 31.9M, in exchange for a
    predicate that prunes — against an endpoint that previously could not be made fast by any
    amount of tuning.
    """
    edges = account_edges(features)
    assert edges.count() == 2 * features.count()

    for direction in ("out", "in"):
        assert edges.filter(f"direction = '{direction}'").count() == features.count()


def test_one_column_answers_both_questions(features):
    """
    THE point. "Who does this account pay" and "who pays this account" used to be a two-column
    OR — the shape Iceberg cannot prune. Here they are one column and one predicate.
    """
    edges = account_edges(features).filter("node = '66_MULE'")

    assert edges.count() == 5                       # 3 out, 2 in
    assert edges.filter("direction = 'out'").count() == 3
    assert edges.filter("direction = 'in'").count() == 2

    paid = {r["counterparty"] for r in edges.filter("direction = 'out'").collect()}
    fed_by = {r["counterparty"] for r in edges.filter("direction = 'in'").collect()}
    assert paid == {"10_SHOP", "20_SHOP", "30_SHOP"}
    assert fed_by == {"77_FEEDER", "88_FEEDER"}


def test_the_counterparty_bank_is_precomputed(features):
    """
    A mule is defined by how many INSTITUTIONS it touches, not by how much it moves. Deriving
    the bank from a substring at query time would mean scanning to compute it — which defeats
    the pruning this table exists for.
    """
    edges = account_edges(features).filter("node = '66_MULE' AND direction = 'out'")
    banks = {r["counterparty_bank"] for r in edges.collect()}
    assert banks == {"10", "20", "30"}


def test_a_transfer_between_two_accounts_of_interest_appears_under_both(features):
    """
    t6 runs 10_SHOP -> 20_SHOP. An investigator holding both accounts must see it from each
    side; the API de-duplicates on transaction_id afterwards, and it can only do that if the
    row is there twice to begin with.
    """
    edges = account_edges(features).filter("node IN ('10_SHOP', '20_SHOP')")
    t6 = edges.filter("transaction_id = 't6'").collect()

    assert len(t6) == 2
    assert {r["direction"] for r in t6} == {"out", "in"}


def test_the_investigation_query_filters_one_column_not_two():
    """
    Read the CODE, because this is the property that decides whether the endpoint is usable.
    An `OR` across src_node and dst_node cannot be pruned by any partitioning, and a reviewer
    reintroducing it would see no test fail and no latency change on a 3,000-row fixture — only
    a 2.3 GB scan on the real table.
    """
    import ast
    import inspect

    from services.case_manager.src import lakehouse

    # The CODE, not the prose. `_transfers` documents the OR precisely in order to explain why
    # it is gone, so a naive text search finds the very string it is checking for — the same
    # trap the case-store test walked into. Parse it and drop the docstring.
    function = ast.parse(inspect.getsource(lakehouse._transfers)).body[0]
    if (function.body and isinstance(function.body[0], ast.Expr)
            and isinstance(function.body[0].value, ast.Constant)):
        function.body = function.body[1:]

    code = ast.dump(ast.Module(body=function.body, type_ignores=[]))

    assert "node IN (" in code
    assert "src_node IN" not in code, "the two-column OR is back; it cannot be pruned"
    assert "dst_node IN" not in code
    assert lakehouse.TABLE == ("gold", "account_edges")


def test_the_bucket_count_is_sane():
    """
    256 buckets over 2.07M accounts: ~8k accounts and ~250k rows each. Enough that a lookup
    reads one bucket out of 256; not so many that the nightly rewrite produces files too small
    to be worth opening — the small-file problem the weekly compaction DAG exists to clean up.
    """
    assert 64 <= BUCKETS <= 1024
    assert BUCKETS & (BUCKETS - 1) == 0, "a power of two, so the hash spreads evenly"
