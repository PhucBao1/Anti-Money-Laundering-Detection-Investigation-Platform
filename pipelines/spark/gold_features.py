"""
Silver -> Gold: point-in-time transaction features + account state for serving.

TWO TABLES, TWO PURPOSES
------------------------
`gold.transaction_features` — one row per transaction, each feature computed from
    STRICTLY PRIOR rows. This is the offline training set, and it is the same
    definition `ml/aml/data.py` computes in pandas.
`gold_serving.account_features` — the LATEST cumulative state per account. This is
    what the online store materialises for scoring. Same aggregation, no cutoff,
    so train and serve agree by construction.

WHY POINT-IN-TIME, LITERALLY
----------------------------
    rowsBetween(Window.unboundedPreceding, -1)
The `-1` excludes the current row. Without it, `src_amt_cum` for a transaction
includes that transaction's own amount, and the degree counts itself — the model
learns to read its own target's footprint. This is the Spark equivalent of
`cumsum() - self`, not `sum()`.

Ordering is `(event_time, transaction_id)`: the source timestamps are minute
resolution, so ties are frequent, and ordering by event_time alone makes the
window boundary non-deterministic — the same job would emit different features on
re-run, which quietly destroys reproducibility.

WHAT IS DELIBERATELY ABSENT
---------------------------
No `historical_fraud_rate`, no `merchant_fraud_rate`. Those aggregate the LABEL
(`is_laundering`) over rows that include the row being scored. The previous
version of this job did exactly that, and it is what let a model reach a fake
ROC-AUC of 0.90 on a dataset whose honest ceiling was 0.60. If a target encoding
is ever wanted it must be out-of-fold and as-of; it does not belong here.
"""
from pyspark.sql import DataFrame
from pyspark.sql import functions as F
from pyspark.sql.window import Window

from fincrime_core.contracts.ids import ID_FIELDS
from pipelines.spark.session import create_spark_session
from pipelines.spark.velocity import add_velocity_features

SOURCE_TABLE = "lakehouse.silver.transactions"
GOLD_DB = "lakehouse.gold"
SERVING_DB = "lakehouse.gold_serving"

# The canonical point-in-time row order. `ml/aml/data.py` sorts by the same tuple
# with its own time column ("timestamp"), so the offline training features and the
# ones computed here agree row for row. See fincrime_core.contracts.ids for why
# ordering by event_time alone is not enough.
CANONICAL_ORDER = ["event_time", *ID_FIELDS]

def _row_local_features(df: DataFrame) -> DataFrame:
    """
    The features that depend only on the row itself — no window, no history. Splitting
    them out lets the incremental path (pipelines/spark/gold_incremental.py) reuse the
    exact same definition over a single day's slice.

    Amounts are log1p'd because they are extremely right-skewed (skew ~757 in the
    source). Standardising instead would not help: an affine map leaves skew unchanged.
    Trees do not care, but the GNN path does.
    """
    return (
        df
        .withColumn("log_paid", F.log1p("amount_paid"))
        .withColumn("log_recv", F.log1p("amount_received"))
        # paid / received, and the epsilon is part of the definition, not defensive
        # noise: ml/aml/data.py trains on exactly this expression.
        .withColumn("amt_ratio", F.col("amount_paid") / (F.col("amount_received") + F.lit(1e-6)))
        .withColumn("same_currency",
                    (F.col("pay_currency") == F.col("recv_currency")).cast("int"))
        .withColumn("cross_bank", (F.col("from_bank") != F.col("to_bank")).cast("int"))
        .withColumn("self_loop", (F.col("src_node") == F.col("dst_node")).cast("int"))
        .withColumn("hour", F.hour("event_time"))
        # Spark's dayofweek is Sunday=1..Saturday=7; pandas' dt.dayofweek is
        # Monday=0..Sunday=6. The model was fit on the pandas convention, so a raw
        # F.dayofweek() here would shift every day by one and silently mis-serve.
        .withColumn("dow", F.pmod(F.dayofweek("event_time") + F.lit(5), F.lit(7)))
        .withColumn("event_date", F.to_date("event_time"))
    )


def _cumulative_features(df: DataFrame, opening: DataFrame | None = None) -> DataFrame:
    """
    The four point-in-time structural features — strongest signals the GBM has.

    The window is prior rows only (`-1` excludes the current row): the Spark form of
    `cumsum() - self`. `opening`, when given, is per-account state as of BEFORE the
    rows in `df` — the running account_features table. Then the cumulative value for a
    row is (opening balance for its account) + (prior rows within `df`). With
    `opening=None` the window sees the whole history and the offset is zero — the
    full-recompute path, unchanged.

    This is exactly why incremental works: over one day, `df` is that day, the window
    sorts only that day, and yesterday's total arrives as a constant per-account offset
    rather than by re-reading yesterday.
    """
    # Built inside the function, not at module scope: `Window.partitionBy` needs a
    # live SparkContext, so a module-level WindowSpec makes the import itself fail.
    src_prior = (Window.partitionBy("src_node").orderBy(*CANONICAL_ORDER)
                 .rowsBetween(Window.unboundedPreceding, -1))
    dst_prior = (Window.partitionBy("dst_node").orderBy(*CANONICAL_ORDER)
                 .rowsBetween(Window.unboundedPreceding, -1))

    prior_out = F.coalesce(F.count("*").over(src_prior), F.lit(0))
    prior_in = F.coalesce(F.count("*").over(dst_prior), F.lit(0))
    prior_out_amt = F.coalesce(F.sum("amount_paid").over(src_prior), F.lit(0.0))
    prior_in_amt = F.coalesce(F.sum("amount_received").over(dst_prior), F.lit(0.0))

    base_out = base_in = F.lit(0)
    base_out_amt = base_in_amt = F.lit(0.0)
    if opening is not None:
        o_src = opening.select(F.col("account").alias("_src_acc"),
                               F.col("out_degree").alias("_o_out"),
                               F.col("out_amount").alias("_o_out_amt"))
        o_dst = opening.select(F.col("account").alias("_dst_acc"),
                               F.col("in_degree").alias("_o_in"),
                               F.col("in_amount").alias("_o_in_amt"))
        df = (df.join(o_src, df["src_node"] == o_src["_src_acc"], "left")
                .join(o_dst, df["dst_node"] == o_dst["_dst_acc"], "left"))
        base_out, base_in = F.coalesce("_o_out", F.lit(0)), F.coalesce("_o_in", F.lit(0))
        base_out_amt = F.coalesce("_o_out_amt", F.lit(0.0))
        base_in_amt = F.coalesce("_o_in_amt", F.lit(0.0))

    return (
        df
        .withColumn("src_outdeg", base_out + prior_out)
        .withColumn("dst_indeg", base_in + prior_in)
        # log1p, like the amounts themselves: cumulative money is just as heavy-tailed.
        # This matches ml/aml/data.py, which trains on the logged value.
        .withColumn("src_amt_cum", F.log1p(base_out_amt + prior_out_amt))
        .withColumn("dst_amt_cum", F.log1p(base_in_amt + prior_in_amt))
        .drop("_src_acc", "_o_out", "_o_out_amt", "_dst_acc", "_o_in", "_o_in_amt")
    )


def transaction_features(silver: DataFrame, opening: DataFrame | None = None,
                         velocity_input: DataFrame | None = None) -> DataFrame:
    """
    Per-transaction features. Mirrors ml.aml.config.EDGE_FEATURES — all 27 of them:
    the 15 base features, plus the 12 windowed ones from pipelines.spark.velocity.

    Full recompute: `transaction_features(silver)` — one call, everything from scratch.
    Incremental: pass `opening` (account state through the previous day) and
    `velocity_input` (the day plus a one-hour tail, for the windows that reach back
    across midnight); the velocity columns are then joined on by transaction_id so the
    context rows do not appear in the output.
    """
    base = _cumulative_features(_row_local_features(silver), opening)

    if velocity_input is None:
        # Full path: velocity over the same rows, inline. Byte-identical to before.
        return add_velocity_features(base)

    from pipelines.spark.velocity import VELOCITY_FEATURES

    velocity = (add_velocity_features(velocity_input)
                .select("transaction_id", *VELOCITY_FEATURES))
    return base.join(velocity, "transaction_id", "left")


def account_features(silver: DataFrame) -> DataFrame:
    """
    Latest cumulative state per account — the online-serving view, and the node
    features the GNN consumes. Sending and receiving are aggregated separately
    then outer-joined: an account may only ever have done one of the two, and an
    inner join would drop exactly the pure-sink accounts that laundering funnels
    money into.
    """
    out = (silver.groupBy(F.col("src_node").alias("account"))
           .agg(F.count("*").alias("out_degree"),
                F.sum("amount_paid").alias("out_amount"),
                F.countDistinct("dst_node").alias("distinct_receivers"),
                F.max("event_time").alias("last_sent_at")))
    inn = (silver.groupBy(F.col("dst_node").alias("account"))
           .agg(F.count("*").alias("in_degree"),
                F.sum("amount_received").alias("in_amount"),
                F.countDistinct("src_node").alias("distinct_senders"),
                F.max("event_time").alias("last_received_at")))

    return (
        out.join(inn, on="account", how="fullouter")
        .fillna(0, subset=["out_degree", "in_degree", "distinct_receivers", "distinct_senders"])
        .fillna(0.0, subset=["out_amount", "in_amount"])
        .withColumn("updated_at", F.current_timestamp())
    )


def daily_summary(silver: DataFrame) -> DataFrame:
    """Analytics rollup. Aggregating the label ACROSS transactions is fine here —
    nothing joins this back onto a training row."""
    return (
        silver
        .withColumn("event_date", F.to_date("event_time"))
        .groupBy("event_date", "payment_format")
        .agg(F.count("*").alias("total_transactions"),
             F.sum(F.col("is_laundering").cast("int")).alias("laundering_transactions"),
             F.sum("amount_paid").alias("total_amount_paid"),
             F.avg("amount_paid").alias("avg_amount_paid"))
    )


def main() -> None:
    spark = create_spark_session("gold_features")
    for db in (GOLD_DB, SERVING_DB):
        spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {db}")

    # The whole history, not one day. A cumulative "prior rows" window over a
    # single day's slice would count only that day, which is not history at all —
    # the previous version made exactly that mistake. Iceberg prunes by partition
    # on read, and the window shuffles by account regardless.
    silver = spark.read.format("iceberg").load(SOURCE_TABLE)

    (transaction_features(silver).writeTo(f"{GOLD_DB}.transaction_features")
     .using("iceberg").partitionedBy(F.days("event_time")).createOrReplace())

    (account_features(silver).writeTo(f"{SERVING_DB}.account_features")
     .using("iceberg").createOrReplace())

    (daily_summary(silver).writeTo(f"{GOLD_DB}.daily_summary")
     .using("iceberg").partitionedBy(F.days("event_date")).createOrReplace())

    print("gold pipeline done")


if __name__ == "__main__":
    main()
