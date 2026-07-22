from datetime import datetime, timedelta

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from pipelines.spark.gold_features import (
    GOLD_DB, SERVING_DB, account_features, transaction_features)
from pipelines.spark.session import create_spark_session

SILVER_TABLE = "lakehouse.silver.transactions"
FEATURES_TABLE = f"{GOLD_DB}.transaction_features"
STATE_TABLE = f"{SERVING_DB}.account_features"

# Velocity windows reach back one hour, so the first rows of a day need the previous
# day's final hour to window correctly. Anything older cannot influence them.
VELOCITY_LOOKBACK = timedelta(hours=1)


def _day_bounds(day) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day)
    return start, start + timedelta(days=1)


def _read_state(spark: SparkSession) -> DataFrame | None:
    """The running account state, or None before the first day has been processed."""
    if not spark.catalog.tableExists(STATE_TABLE):
        return None
    return spark.read.table(STATE_TABLE)


def merge_state(opening: DataFrame | None, day_rows: DataFrame) -> DataFrame:
    """
    Fold one day's per-account aggregates into the opening state.

    Additive fields are summed; last-seen is a max; distinct counts are carried from
    the opening value (see STATE HONESTY). A full outer join keeps accounts that only
    appear on one side — a mule that only ever receives must not be dropped.
    """
    day = account_features(day_rows).withColumnRenamed("updated_at", "_ignore").drop("_ignore")
    if opening is None:
        return day.withColumn("updated_at", F.current_timestamp())

    o = opening.alias("o")
    d = day.alias("d")
    joined = o.join(d, on="account", how="fullouter")

    def add(col):
        return F.coalesce(F.col(f"o.{col}"), F.lit(0)) + F.coalesce(F.col(f"d.{col}"), F.lit(0))

    return joined.select(
        "account",
        add("out_degree").alias("out_degree"),
        (F.coalesce(F.col("o.out_amount"), F.lit(0.0))
         + F.coalesce(F.col("d.out_amount"), F.lit(0.0))).alias("out_amount"),
        # Not additive across days; keep the opening count, fall back to the day's for a
        # first-seen account. The full rebuild makes this exact again.
        F.coalesce(F.col("o.distinct_receivers"), F.col("d.distinct_receivers")).alias("distinct_receivers"),
        F.greatest(F.col("o.last_sent_at"), F.col("d.last_sent_at")).alias("last_sent_at"),
        add("in_degree").alias("in_degree"),
        (F.coalesce(F.col("o.in_amount"), F.lit(0.0))
         + F.coalesce(F.col("d.in_amount"), F.lit(0.0))).alias("in_amount"),
        F.coalesce(F.col("o.distinct_senders"), F.col("d.distinct_senders")).alias("distinct_senders"),
        F.greatest(F.col("o.last_received_at"), F.col("d.last_received_at")).alias("last_received_at"),
        F.current_timestamp().alias("updated_at"),
    )


def day_features(silver: DataFrame, day, opening: DataFrame | None) -> DataFrame:
    """The gold.transaction_features rows for a single day, using the opening state."""
    start, end = _day_bounds(day)
    in_day = (F.col("event_time") >= F.lit(start)) & (F.col("event_time") < F.lit(end))
    day_rows = silver.filter(in_day)

    # The day plus its one-hour tail, so velocity windows that straddle midnight see the
    # rows they should. Cumulative features must NOT see the tail (the opening state
    # already counts it), so they run over day_rows only — hence the split inputs.
    context = silver.filter((F.col("event_time") >= F.lit(start - VELOCITY_LOOKBACK))
                            & (F.col("event_time") < F.lit(start)))
    velocity_input = day_rows.unionByName(context)

    return transaction_features(day_rows, opening=opening, velocity_input=velocity_input)


def process_day(spark: SparkSession, day) -> int:
    """
    Materialise one day into gold.transaction_features and advance the account state.

    Returns the row count written. Idempotent on the features table
    (overwritePartitions replaces only that day), but the state advance is not: the
    driver processes each day exactly once, in order.
    """
    silver = spark.read.table(SILVER_TABLE)
    opening = _read_state(spark)

    features = day_features(silver, day, opening)
    (features.writeTo(FEATURES_TABLE).using("iceberg")
     .partitionedBy(F.days("event_time")).createOrReplace()
     if not spark.catalog.tableExists(FEATURES_TABLE)
     else features.writeTo(FEATURES_TABLE).overwritePartitions())

    start, end = _day_bounds(day)
    day_rows = silver.filter((F.col("event_time") >= F.lit(start))
                             & (F.col("event_time") < F.lit(end)))
    merge_state(opening, day_rows).writeTo(STATE_TABLE).using("iceberg").createOrReplace()

    return features.count()


def _pending_days(spark: SparkSession) -> list:
    """Days present in silver but not yet in gold.transaction_features, ascending."""
    silver_days = {r.d for r in spark.read.table(SILVER_TABLE)
                   .select(F.to_date("event_time").alias("d")).distinct().collect()}
    done = set()
    if spark.catalog.tableExists(FEATURES_TABLE):
        done = {r.d for r in spark.read.table(FEATURES_TABLE)
                .select(F.to_date("event_time").alias("d")).distinct().collect()}
    return sorted(silver_days - done)


def main() -> None:
    spark = create_spark_session("gold_incremental")
    for db in (GOLD_DB, SERVING_DB):
        spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {db}")

    pending = _pending_days(spark)
    if not pending:
        print("gold is up to date; nothing to process")
        return

    print(f"processing {len(pending)} day(s): {pending[0]} .. {pending[-1]}")
    for day in pending:
        n = process_day(spark, day)
        print(f"  {day}: {n:,} rows")
    print("gold incremental done")


if __name__ == "__main__":
    main()