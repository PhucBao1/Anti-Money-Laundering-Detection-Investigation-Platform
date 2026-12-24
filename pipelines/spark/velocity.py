"""
The twelve windowed features, in Spark — the offline twin of ml/aml/velocity.py.

Three engines now compute this one definition:

    services/streaming_engine/src/streaming_engine/sql/views/{sender_velocity,receiver_fanin}_1h.sql
        Flink, HOP(slide 5 minutes, size 1 hour), feeding Redis at scoring time
    ml/aml/velocity.py
        pandas, for the CSV training path
    this module
        Spark, so `gold.transaction_features` carries what the model actually eats

Only the last two are point-in-time by construction. A row's window is the twelve
5-minute buckets STRICTLY BEFORE its own bucket — `[b - 12, b - 1]` — which is what
Flink has finished emitting when the transaction arrives. Including bucket `b` would
let a transaction see itself and its neighbours from the same five minutes, and the
model would learn a burst it cannot observe in production.

`rangeBetween` on the bucket ordinal, not `rowsBetween`: the frame is defined by how
far back in TIME a row is, not by how many rows separate them. Two accounts with the
same bucket see the same window whether one sent three transactions in it or thirty.
"""
from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F
from pyspark.sql.window import Window

# Must agree with ml/aml/velocity.py and the Flink views.
SLIDE_SECONDS = 5 * 60
WINDOW_SECONDS = 60 * 60
BUCKETS_PER_WINDOW = WINDOW_SECONDS // SLIDE_SECONDS   # 12

SENDER_FEATURES = [
    "tx_count_1h", "total_amount_1h", "avg_amount_1h", "max_amount_1h",
    "distinct_receivers_1h", "distinct_banks_1h", "cross_bank_ratio_1h",
]
RECEIVER_FEATURES = [
    "tx_count_in_1h", "total_amount_in_1h", "avg_amount_in_1h",
    "distinct_senders_1h", "distinct_sender_banks_1h",
]
VELOCITY_FEATURES = SENDER_FEATURES + RECEIVER_FEATURES

BUCKET_COLUMN = "_bucket"
CROSS_BANK_COLUMN = "_cross_bank"


def _prior_window(key: str) -> Window:
    """The twelve buckets before this row's bucket. `-1` is what excludes the present."""
    return (Window.partitionBy(key).orderBy(BUCKET_COLUMN)
            .rangeBetween(-BUCKETS_PER_WINDOW, -1))


def _distinct_count(column: str, window: Window) -> Column:
    """
    Spark has no `countDistinct` over a window frame, so collect the set and measure
    it. Bounded by an hour of one account's traffic, not by the table.
    """
    return F.size(F.collect_set(column).over(window))


def add_velocity_features(df: DataFrame) -> DataFrame:
    """
    Add the twelve windowed features to a silver-shaped DataFrame.

    Needs `event_time`, `src_node`, `dst_node`, `from_bank`, `to_bank`,
    `amount_paid`, `amount_received`.
    """
    sender = _prior_window("src_node")
    receiver = _prior_window("dst_node")

    tx_count = F.count("*").over(sender)
    total = F.coalesce(F.sum("amount_paid").over(sender), F.lit(0.0))
    crossings = F.coalesce(F.sum(CROSS_BANK_COLUMN).over(sender), F.lit(0))

    tx_count_in = F.count("*").over(receiver)
    total_in = F.coalesce(F.sum("amount_received").over(receiver), F.lit(0.0))

    return (
        df
        # Integer 5-minute grid point. floor() of a negative epoch would round the
        # wrong way, but event times here are all post-1970.
        .withColumn(BUCKET_COLUMN,
                    (F.unix_timestamp("event_time") / F.lit(SLIDE_SECONDS)).cast("long"))
        .withColumn(CROSS_BANK_COLUMN, (F.col("from_bank") != F.col("to_bank")).cast("int"))

        .withColumn("tx_count_1h", tx_count.cast("double"))
        .withColumn("total_amount_1h", total)
        # An account with no prior window has no average and no maximum. Zero, not
        # null: that is what the pandas frame records, and what a Redis miss serves.
        .withColumn("avg_amount_1h",
                    F.when(tx_count > 0, total / tx_count).otherwise(F.lit(0.0)))
        .withColumn("max_amount_1h",
                    F.coalesce(F.max("amount_paid").over(sender), F.lit(0.0)))
        .withColumn("distinct_receivers_1h", _distinct_count("dst_node", sender).cast("double"))
        .withColumn("distinct_banks_1h", _distinct_count("to_bank", sender).cast("double"))
        .withColumn("cross_bank_ratio_1h",
                    F.when(tx_count > 0, crossings / tx_count).otherwise(F.lit(0.0)))

        .withColumn("tx_count_in_1h", tx_count_in.cast("double"))
        .withColumn("total_amount_in_1h", total_in)
        .withColumn("avg_amount_in_1h",
                    F.when(tx_count_in > 0, total_in / tx_count_in).otherwise(F.lit(0.0)))
        .withColumn("distinct_senders_1h", _distinct_count("src_node", receiver).cast("double"))
        .withColumn("distinct_sender_banks_1h",
                    _distinct_count("from_bank", receiver).cast("double"))

        .drop(BUCKET_COLUMN, CROSS_BANK_COLUMN)
    )
