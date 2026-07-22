"""
Bronze -> Silver for the IBM AML transaction stream.

Silver is the typed, deduplicated, contract-conformant copy of bronze. It adds
nothing derived: every feature belongs in gold, where it can be computed
point-in-time. What silver guarantees is (a) one row per transaction_id, and
(b) types that downstream jobs can rely on.

IDEMPOTENCY. The MERGE keys on `transaction_id`, which the producers derive
deterministically from the source row (sha1 over event_time, both endpoints,
amount, currency). So replaying the same Kafka offsets, or re-running this job
over an overlapping bronze window, converges to the same silver table instead of
duplicating rows. That is the whole reason the id is a hash and not a uuid4.

NODE IDENTITY. `src_node = from_bank || '_' || from_account`. Account numbers
repeat across banks in this dataset, so an account id alone is not a graph node
and joining on it silently merges two distinct accounts.
"""
import os

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from pipelines.spark.session import create_spark_session

BRONZE_TABLE = os.getenv("BRONZE_TABLE", "lakehouse.bronze.raw_transactions")
SILVER_TABLE = os.getenv("SILVER_TABLE", "lakehouse.silver.transactions")

# The seven payment formats actually present in the source, normalised to lower
# case by the ingestion contract. Anything else is a contract violation.
VALID_PAYMENT_FORMATS = [
    "ach", "bitcoin", "cash", "cheque", "credit card", "reinvestment", "wire",
]

# Silver's columns, in the order the table declares them. `MERGE ... INSERT *` matches
# source to target positionally, so this list and ensure_silver_table() must agree.
SILVER_COLUMNS = [
    "transaction_id", "event_time",
    "from_bank", "from_account", "to_bank", "to_account",
    "src_node", "dst_node",
    "amount_paid", "pay_currency", "amount_received", "recv_currency",
    "payment_format", "is_laundering", "processed_at",
]


def to_silver(bronze: DataFrame) -> DataFrame:
    """Type, validate and enrich bronze rows with their graph node ids."""
    return (
        bronze
        .withColumn("event_time", F.to_timestamp("event_time"))
        .withColumn("amount_paid", F.col("amount_paid").cast("double"))
        .withColumn("amount_received", F.col("amount_received").cast("double"))
        .withColumn("payment_format", F.lower(F.trim(F.col("payment_format"))))
        .withColumn("is_laundering", F.col("is_laundering").cast("boolean"))
        # Graph node ids: (bank, account), never the bare account.
        .withColumn("src_node", F.concat_ws("_", "from_bank", "from_account"))
        .withColumn("dst_node", F.concat_ws("_", "to_bank", "to_account"))
        .filter(F.col("transaction_id").isNotNull())
        .filter(F.col("event_time").isNotNull())
        .filter(F.col("amount_paid") > 0)
        .filter(F.col("amount_received") > 0)
        .filter(F.col("payment_format").isin(VALID_PAYMENT_FORMATS))
        # Within one batch the same id can arrive twice (Kafka at-least-once).
        # Deduplicate here so the MERGE sees a unique key; the MERGE then handles
        # duplicates ACROSS batches.
        .dropDuplicates(["transaction_id"])
        .withColumn("processed_at", F.current_timestamp())
        # Bronze also carries kafka_partition / kafka_offset / ingest_time. They stay
        # in bronze: silver is the contract-conformant copy, and `MERGE ... INSERT *`
        # requires the source to have exactly the target's columns.
        .select(*SILVER_COLUMNS)
    )


def ensure_silver_table(spark: SparkSession) -> None:
    spark.sql("CREATE NAMESPACE IF NOT EXISTS lakehouse.silver")
    spark.sql(f"""
        CREATE TABLE IF NOT EXISTS {SILVER_TABLE} (
            transaction_id  STRING,
            event_time      TIMESTAMP,
            from_bank       STRING,
            from_account    STRING,
            to_bank         STRING,
            to_account      STRING,
            src_node        STRING,
            dst_node        STRING,
            amount_paid     DOUBLE,
            pay_currency    STRING,
            amount_received DOUBLE,
            recv_currency   STRING,
            payment_format  STRING,
            is_laundering   BOOLEAN,
            processed_at    TIMESTAMP
        )
        USING iceberg
        PARTITIONED BY (days(event_time))
        TBLPROPERTIES (
            -- merge-on-read: an UPDATE writes a small delete file instead of
            -- rewriting a whole 128 MB data file for the few rows a re-run touches.
            -- The read cost this shifts onto gold is paid back by the weekly
            -- compaction job (pipelines/spark/maintenance/compact_tables.py).
            'write.merge.mode' = 'merge-on-read',
            'write.update.mode' = 'merge-on-read',
            'write.delete.mode' = 'merge-on-read',
            'write.target-file-size-bytes' = '134217728'
        )
    """)


def main() -> None:
    spark = create_spark_session("bronze_to_silver")
    ensure_silver_table(spark)

    silver = to_silver(spark.read.table(BRONZE_TABLE)).cache()
    silver.createOrReplaceTempView("staging_transactions")

    # Silver is partitioned by days(event_time). Without a predicate on event_time the
    # MERGE has to scan EVERY partition to find matches, so it gets slower as silver
    # grows even when the batch only adds one day. Bound the target to the days the
    # staging rows actually touch, and Iceberg prunes the rest at plan time.
    #
    # Correctness: transaction_id is a sha1 OF event_time (among other fields), so any
    # target row that matches an id shares its event_time and cannot fall outside this
    # range. The predicate narrows the scan, never the set of true matches.
    bounds = silver.selectExpr("min(event_time) lo", "max(event_time) hi").first()
    if bounds.lo is None:
        print("no staging rows; nothing to merge")
        return

    spark.sql(f"""
        MERGE INTO {SILVER_TABLE} t
        USING staging_transactions s
        ON t.transaction_id = s.transaction_id
           AND t.event_time BETWEEN TIMESTAMP '{bounds.lo}' AND TIMESTAMP '{bounds.hi}'
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
    """)
    print(f"MERGE into {SILVER_TABLE} completed")


if __name__ == "__main__":
    main()
