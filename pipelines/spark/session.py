"""
The one Spark session builder. Every job uses it, so every job reads and writes the
same Iceberg catalog.

The catalog is env-driven for a reason. In the platform it is JDBC metadata in
Postgres over data in S3-compatible storage. To run the medallion on real rows without standing up
six containers — seed bronze from the CSV, then bronze -> silver -> gold — point it at
a `hadoop` catalog rooted in a temp directory:

    ICEBERG_CATALOG_TYPE=hadoop ICEBERG_WAREHOUSE=/tmp/fraud-warehouse \\
        python -m pipelines.spark.bronze_to_silver

Same tables, same MERGE, same snapshots. Only the metadata lives somewhere else.
"""
import logging
import os

from pyspark.sql import SparkSession

logger = logging.getLogger(__name__)

CATALOG = "lakehouse"
NAMESPACES = ("bronze", "silver", "gold", "gold_serving")


def _default_shuffle_partitions() -> str:
    """
    Spark's default of 200 is for a cluster; the old hardcoded 8 was for a laptop and
    left 11 of 12 cores idle while each task sorted millions of rows and spilled.

    Aim for a few partitions per core and let AQE (coalescePartitions, enabled below)
    merge away the ones that end up small. So this is an upper bound, not a fixed count:
    over-shooting costs a little scheduling, under-shooting costs spilled sorts.
    """
    return str(max(16, (os.cpu_count() or 4) * 4))


def create_spark_session(app_name: str = "fraud_platform") -> SparkSession:
    catalog_type = os.getenv("ICEBERG_CATALOG_TYPE", "jdbc")
    warehouse = os.getenv("ICEBERG_WAREHOUSE", "s3a://warehouse/")

    builder = (
        SparkSession.builder
        .appName(app_name)
        .config("spark.sql.extensions",
                "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
        .config(f"spark.sql.catalog.{CATALOG}", "org.apache.iceberg.spark.SparkCatalog")
        .config(f"spark.sql.catalog.{CATALOG}.type", catalog_type)
        .config(f"spark.sql.catalog.{CATALOG}.warehouse", warehouse)
        .config("spark.sql.defaultCatalog", CATALOG)
        .config("spark.sql.legacy.parquet.nanosAsLong", "true")
        .config("spark.sql.adaptive.enabled", "true")
        .config("spark.sql.adaptive.coalescePartitions.enabled", "true")
        .config("spark.sql.shuffle.partitions",
                os.getenv("SPARK_SHUFFLE_PARTITIONS", _default_shuffle_partitions()))
        .config("spark.sql.files.maxPartitionBytes", "134217728")
    )

    if catalog_type == "jdbc":
        # The platform: catalog metadata in Postgres, data in S3-compatible storage.
        logger.info(f"Spark session ({app_name}): JDBC catalog over S3")
        builder = (
            builder
            .config(f"spark.sql.catalog.{CATALOG}.io-impl", "org.apache.iceberg.aws.s3.S3FileIO")
            .config(f"spark.sql.catalog.{CATALOG}.uri",
                    os.getenv("ICEBERG_JDBC_URI",
                              "jdbc:postgresql://postgres-catalog:5432/iceberg_metadata"))
            .config(f"spark.sql.catalog.{CATALOG}.jdbc.user", os.environ["ICEBERG_JDBC_USER"])
            .config(f"spark.sql.catalog.{CATALOG}.jdbc.password",
                    os.environ["ICEBERG_JDBC_PASSWORD"])
            .config(f"spark.sql.catalog.{CATALOG}.s3.endpoint",
                    os.getenv("S3_ENDPOINT", "http://object-store:8333"))
            .config(f"spark.sql.catalog.{CATALOG}.s3.path-style-access", "true")
            .config("spark.hadoop.fs.s3a.endpoint", os.getenv("S3_ENDPOINT", "http://object-store:8333"))
            .config("spark.hadoop.fs.s3a.endpoint.region", "us-east-1")
            .config("spark.hadoop.fs.s3a.access.key", os.environ["AWS_ACCESS_KEY_ID"])
            .config("spark.hadoop.fs.s3a.secret.key", os.environ["AWS_SECRET_ACCESS_KEY"])
            .config("spark.hadoop.fs.s3a.path.style.access", "true")
            .config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem")
            .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
            .config("spark.hadoop.fs.s3a.aws.credentials.provider",
                    "org.apache.hadoop.fs.s3a.SimpleAWSCredentialsProvider")
        )
    else:
        # `hadoop`: metadata and data side by side in one directory. No services.
        logger.info(f"Spark session ({app_name}): {catalog_type} catalog at {warehouse}")

    spark = builder.getOrCreate()

    for namespace in NAMESPACES:
        spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {CATALOG}.{namespace}")
    return spark
