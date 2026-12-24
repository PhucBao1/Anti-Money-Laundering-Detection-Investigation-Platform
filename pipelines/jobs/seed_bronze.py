"""
Seed a real Iceberg bronze table from the source CSV — no broker, no object store.

The medallion normally fills bronze from the stream: Kafka -> Flink -> Iceberg. That
chain needs six containers. When what you want is to exercise bronze -> silver -> gold
on real rows, this writes the same Iceberg table directly, against a `hadoop` catalog
rooted at a directory you can delete afterwards.

    docker run --rm -v "$PWD":/w -v /tmp/wh:/tmp/wh -w /w apache/spark:3.5.1 \\
      /opt/spark/bin/spark-submit \\
        --packages org.apache.iceberg:iceberg-spark-runtime-3.5_2.12:1.5.0 \\
        pipelines/jobs/seed_bronze.py --rows 200000 --warehouse /tmp/wh

Pure Spark on purpose: the Spark images carry no pandas, and computing the id in SQL
lets us assert it matches the one `fincrime_core.contracts` derives in Python.

Not a test fixture. `tests/` builds DataFrames in memory and touches no storage.
"""
from __future__ import annotations

import argparse

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

RAW_COLUMNS = [
    "timestamp", "from_bank", "from_account", "to_bank", "to_account",
    "amount_received", "recv_currency", "amount_paid", "pay_currency",
    "payment_format", "is_laundering",
]
TIMESTAMP_FORMAT = "yyyy/MM/dd HH:mm"


def local_session(warehouse: str) -> SparkSession:
    """
    A `hadoop` Iceberg catalog over a plain directory: real Iceberg tables, real
    snapshots, real MERGE — without MinIO or the JDBC catalog. The production session
    (pipelines/spark/session.py) uses JDBC + S3; this differs only in where the
    metadata lives.
    """
    return (SparkSession.builder
            .appName("seed_bronze")
            .config("spark.sql.extensions",
                    "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
            .config("spark.sql.catalog.lakehouse", "org.apache.iceberg.spark.SparkCatalog")
            .config("spark.sql.catalog.lakehouse.type", "hadoop")
            .config("spark.sql.catalog.lakehouse.warehouse", warehouse)
            .config("spark.sql.defaultCatalog", "lakehouse")
            .config("spark.sql.shuffle.partitions", "8")
            .getOrCreate())


def transaction_id_expr():
    """
    The same sha1 the producers derive, expressed in SQL.

        sha1("<iso8601 seconds>|from_bank|from_account|to_bank|to_account|%.2f|currency")

    `format_string('%.2f', ...)` and not `format_number`, which inserts thousands
    separators and would hash "6,794.63".
    """
    payload = F.concat_ws(
        "|",
        F.date_format("event_time", "yyyy-MM-dd'T'HH:mm:ss"),
        F.col("from_bank"), F.col("from_account"),
        F.col("to_bank"), F.col("to_account"),
        F.format_string("%.2f", F.col("amount_paid")),
        F.col("pay_currency"),
    )
    return F.sha1(payload)


def read_source(spark: SparkSession, csv_path: str, rows: int | None):
    schema = ", ".join(f"{c} STRING" for c in RAW_COLUMNS)
    df = spark.read.option("header", True).schema(schema).csv(csv_path)
    if rows:
        df = df.limit(rows)

    return (
        df
        .withColumn("event_time", F.to_timestamp("timestamp", TIMESTAMP_FORMAT))
        .withColumn("amount_paid", F.col("amount_paid").cast("double"))
        .withColumn("amount_received", F.col("amount_received").cast("double"))
        # The ingestion contract lowercases this before it ever reaches Kafka.
        .withColumn("payment_format", F.lower(F.trim(F.col("payment_format"))))
        .withColumn("is_laundering", F.col("is_laundering").cast("int").cast("boolean"))
        .withColumn("transaction_id", transaction_id_expr())
        # Honest placeholders: there is no Kafka behind a CSV. Bronze declares these
        # columns, and pretending we know the partition would be worse than a zero.
        .withColumn("kafka_partition", F.lit(0))
        .withColumn("kafka_offset", F.monotonically_increasing_id())
        .withColumn("ingest_time", F.current_timestamp())
        .select("transaction_id", "event_time", "from_bank", "from_account", "to_bank",
                "to_account", "amount_paid", "pay_currency", "amount_received",
                "recv_currency", "payment_format", "is_laundering",
                "kafka_partition", "kafka_offset", "ingest_time")
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed an Iceberg bronze table from the AML CSV")
    parser.add_argument("--csv", default="data/HI-Medium_Trans.csv")
    parser.add_argument("--rows", type=int, default=200_000,
                        help="Leading rows of the CSV; 0 reads the whole file")
    parser.add_argument("--warehouse", default="/tmp/fraud-warehouse",
                        help="Local Iceberg warehouse directory. Safe to delete.")
    parser.add_argument("--table", default="lakehouse.bronze.raw_transactions")
    args = parser.parse_args()

    spark = local_session(args.warehouse)
    spark.sql("CREATE NAMESPACE IF NOT EXISTS lakehouse.bronze")

    bronze = read_source(spark, args.csv, args.rows or None)
    bronze.writeTo(args.table).using("iceberg").createOrReplace()

    written = spark.read.table(args.table)
    print(f"\nseeded {written.count():,} rows into {args.table} at {args.warehouse}")
    print(f"distinct transaction_id: {written.select('transaction_id').distinct().count():,}")
    written.select("transaction_id", "event_time", "from_bank", "payment_format").show(3, False)

    print("now run the medallion against it:")
    print(f"  BRONZE_TABLE={args.table} python -m pipelines.spark.bronze_to_silver")

    spark.stop()


if __name__ == "__main__":
    main()
