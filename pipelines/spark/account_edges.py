"""
The adjacency table: the access path the investigation API has never had.

THE BUG THIS FIXES
------------------
`gold.transaction_features` is PARTITIONED BY days(event_time). The investigation API asks:

    WHERE src_node IN (...) OR dst_node IN (...)

and Iceberg prunes nothing. Not because a node partition is missing — because of the OR.

A file can be skipped only when EVERY branch of the predicate rules it out. An OR across two
DIFFERENT columns can never do that: a file whose src_node range excludes the account might
still hold a row whose dst_node matches. So every scan reads all 28 daily partitions, all
31.9M rows, 2.3 GB from object storage — per hop. A 2-hop neighbourhood scans the table twice.

Partitioning gold by node would not have fixed it. You can only sort an edge by one of its two
endpoints, and the OR needs both.

WHAT THIS TABLE DOES INSTEAD
----------------------------
It writes each transfer TWICE — once from each endpoint's point of view — and turns a
two-column OR into a one-column IN:

    WHERE node IN (...)

which prunes. Bucketing by `node` sends an account's rows to one bucket out of 256, and sorting
within the file gives Iceberg min/max stats that skip most of what remains.

The cost is honest and it is small: 63.8M rows instead of 31.9M, and a Spark job that runs once
a night beside the medallion. The alternative was an investigation endpoint that could not be
made fast by any amount of tuning, because the query shape forbade it.

WHAT THIS IS NOT
----------------
It is not a graph database, and it does not pretend to be. It answers "who has this account
dealt with", one hop at a time. It cannot answer "is this account on a 5-hop cycle" — that is a
variable-length path query, and no amount of SQL over 63.8M rows will express it. CYCLE and
STACK, two of the eight typologies in this dataset, need a real graph engine. This table is
what would load one.
"""
from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from pipelines.spark.session import create_spark_session

GOLD_DB = "lakehouse.gold"
SOURCE_TABLE = f"{GOLD_DB}.transaction_features"
TARGET_TABLE = f"{GOLD_DB}.account_edges"

# 256 buckets over 2.07M accounts: ~8k accounts and ~250k rows per bucket. A node lookup reads
# one bucket out of 256 instead of the whole table.
#
# Not more: the table is rewritten nightly, and 256 buckets over 63.8M rows already gives files
# in the low hundreds of megabytes. Push to 4096 and Iceberg spends its time on metadata for
# files too small to be worth opening — the small-file problem, which the weekly compaction DAG
# exists to clean up after.
BUCKETS = 256


def account_edges(features: DataFrame) -> DataFrame:
    """
    One row per (account, transfer) — so two rows per transfer.

    `direction` is what the duplication buys. From the sender's row the counterparty is the
    receiver and the money went OUT; from the receiver's row it is the other way round. An
    investigator asking "who feeds this mule" and "who does it feed" is asking one question
    with two values of this column, against one column of node ids.
    """
    common = [
        F.col("transaction_id"),
        F.col("event_time"),
        F.col("log_paid"),
        F.col("payment_format"),
        F.col("pay_currency"),
        F.col("is_laundering"),
    ]

    outgoing = features.select(
        F.col("src_node").alias("node"),
        F.col("dst_node").alias("counterparty"),
        F.lit("out").alias("direction"),
        *common,
    )
    incoming = features.select(
        F.col("dst_node").alias("node"),
        F.col("src_node").alias("counterparty"),
        F.lit("in").alias("direction"),
        *common,
    )

    # `bank` is the prefix of the node id — "bank_account" — and it is not decoration. A mule is
    # defined by how many INSTITUTIONS it touches, so "distinct counterparty banks in an hour"
    # is the question, and computing it from a substring at query time defeats the pruning this
    # table exists for.
    return (outgoing.unionByName(incoming)
            .withColumn("counterparty_bank",
                        F.split(F.col("counterparty"), "_", 2).getItem(0)))


def main() -> None:
    spark = create_spark_session("account_edges")
    spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {GOLD_DB}")

    features = spark.read.format("iceberg").load(SOURCE_TABLE)
    edges = account_edges(features)

    # sortWithinPartitions, not orderBy. A global sort would shuffle 63.8M rows through one
    # ordering to produce files that Iceberg reads independently anyway — the only thing that
    # matters is that the rows INSIDE each file are clustered by node, so the file's min/max
    # stats are tight enough to skip it.
    (edges.sortWithinPartitions("node", "event_time")
          .writeTo(TARGET_TABLE)
          .using("iceberg")
          .partitionedBy(F.bucket(BUCKETS, "node"))
          .createOrReplace())

    written = spark.table(TARGET_TABLE).count()
    source = features.count()
    print(f"{TARGET_TABLE}: {written:,} rows from {source:,} transfers "
          f"({written / max(source, 1):.1f}x — one per endpoint)")
    print(f"bucketed into {BUCKETS} by node; a single-account lookup now reads one of them")


if __name__ == "__main__":
    main()
