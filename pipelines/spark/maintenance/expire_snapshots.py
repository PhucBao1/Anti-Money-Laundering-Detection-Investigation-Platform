"""
Expire Iceberg snapshots older than a week.

Every MERGE and every createOrReplace leaves an immutable snapshot, and merge-on-read
leaves orphaned data/delete files once compaction supersedes them. Without expiry the
metadata and the object store grow without bound. Seven days keeps enough history for
time-travel debugging and rollback while reclaiming the rest.

Run this AFTER compaction: compaction is what makes the old files unreferenced, and
expiry is what deletes them.
"""
from pipelines.spark.session import create_spark_session

from pipelines.spark.maintenance.compact_tables import TABLES

RETENTION = "7"  # days


def main() -> None:
    spark = create_spark_session("expire_snapshots")
    for table in TABLES:
        result = spark.sql(f"""
            CALL lakehouse.system.expire_snapshots(
                table => '{table}',
                older_than => CURRENT_TIMESTAMP - INTERVAL '{RETENTION}' DAYS
            )
        """).first()
        print(f"expired {table}: "
              f"{result['deleted_data_files_count']} data files, "
              f"{result['deleted_manifest_files_count']} manifests")


if __name__ == "__main__":
    main()
