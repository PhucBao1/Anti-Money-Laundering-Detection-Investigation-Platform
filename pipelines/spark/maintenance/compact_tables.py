"""
Compact small data files, and merge away the delete files that merge-on-read leaves.

Silver is written merge-on-read (see bronze_to_silver.ensure_silver_table), so a
re-run's UPDATEs accumulate position-delete files that every downstream read must
reconcile. rewrite_data_files with a bin-pack strategy rewrites the small files into
target-sized ones and applies the deletes, so reads stop paying for them.

This is maintenance: it belongs on a weekly schedule, not in the nightly ETL, which is
why gold_features.py no longer calls it inline. Idempotent and safe to re-run.
"""
from pipelines.spark.session import create_spark_session

# The tables the medallion actually writes today. The velocity/fan-in aggregates live
# in gold_serving.account_features; the Nigeria-era risk/device tables are gone.
TABLES = [
    "lakehouse.silver.transactions",
    "lakehouse.gold.transaction_features",
    "lakehouse.gold.daily_summary",
    "lakehouse.gold_serving.account_features",
]


def main() -> None:
    spark = create_spark_session("compact_tables")
    for table in TABLES:
        result = spark.sql(f"""
            CALL lakehouse.system.rewrite_data_files(
                table => '{table}',
                options => map('min-input-files', '5')
            )
        """).first()
        # The procedure reports how much it actually touched, so the log is evidence,
        # not just "done".
        print(f"compacted {table}: "
              f"{result['rewritten_data_files_count']} files -> "
              f"{result['added_data_files_count']}")


if __name__ == "__main__":
    main()
