-- Bronze: the raw transaction stream, landed in Iceberg by Flink.
--
-- WHAT THIS REPLACES
-- Kafka Connect's S3 sink wrote bare Parquet to
-- `s3a://warehouse/bronze/raw_transactions/year=/month=/day=`, which Spark read back
-- through a `*/*/*` glob. That meant:
--   * no time travel, no schema evolution, no compaction — a medallion in name only;
--   * `flush.size: 10000` and `rotate.interval.ms: 300000` gave five-minute latency
--     and the classic small-file problem;
--   * the glob broke the moment anyone changed `path.format`;
--   * and it stored the payload alone — no partition, no offset, no ingest time, so
--     bronze could not answer where a row came from.
-- It was also a second streaming runtime to operate, doing a job the Flink cluster
-- was already positioned to do.
--
-- WHY IT IS SAFE FOR FLINK TO OWN BRONZE
-- The earlier objection — "a windowed operator drops late events, and bronze must
-- keep everything" — does not apply. This is a straight projection with no window and
-- no watermark to be late against. Nothing is filtered.
--
-- UPSERT ON transaction_id
-- Flink's sinks are at-least-once: after a restart the job replays from its last
-- checkpoint and re-emits rows it had already written. The id is a deterministic hash
-- of the source row, so a replayed row upserts onto itself. The kafka_offset of the
-- surviving row is then the offset of the last delivery, not the first — a fact worth
-- knowing when reading it, and a fair price for a bronze layer that never
-- double-counts.
CREATE TABLE bronze_transactions (
    transaction_id  STRING,
    event_time      TIMESTAMP(3),

    from_bank       STRING,
    from_account    STRING,
    to_bank         STRING,
    to_account      STRING,

    amount_paid     DOUBLE,
    pay_currency    STRING,
    amount_received DOUBLE,
    recv_currency   STRING,

    payment_format  STRING,
    is_laundering   BOOLEAN,

    -- Provenance. Absent from the Connect-written bronze.
    kafka_partition INT,
    kafka_offset    BIGINT,
    ingest_time     TIMESTAMP_LTZ(3),

    PRIMARY KEY (transaction_id) NOT ENFORCED
)
WITH (
    'connector' = 'iceberg',
    'catalog-name' = 'lakehouse',
    -- `catalog-impl`, not `catalog-type`. Flink's Iceberg connector accepts only
    -- 'hive', 'hadoop' or 'rest' as a catalog-type and rejects 'jdbc' outright:
    --     UnsupportedOperationException: Unknown catalog-type: jdbc
    -- Any other catalog has to be named by its implementing class. Spark's
    -- SparkCatalog does accept type=jdbc, which is why pipelines/spark/session.py
    -- looks different while pointing at the same catalog.
    'catalog-impl' = 'org.apache.iceberg.jdbc.JdbcCatalog',
    'io-impl' = 'org.apache.iceberg.aws.s3.S3FileIO',
    'uri' = 'jdbc:postgresql://postgres-catalog:5432/iceberg_metadata',
    'jdbc.user' = '${POSTGRES_ICEBERG_USER}',
    'jdbc.password' = '${POSTGRES_ICEBERG_PASSWORD}',
    'warehouse' = 's3a://warehouse/',
    's3.endpoint' = '${S3_ENDPOINT}',
    's3.access-key' = '${AWS_ACCESS_KEY_ID}',
    's3.secret-key' = '${AWS_SECRET_ACCESS_KEY}',
    's3.path-style-access' = 'true',
    -- `catalog-database` / `catalog-table`, not `database-name` / `table-name`.
    -- Flink's Iceberg connector ignores the latter pair SILENTLY and falls back to the
    -- Flink table's own name, so this DDL created `default_database.bronze_transactions`
    -- while Spark read `lakehouse.bronze.raw_transactions` — two different tables, no
    -- error anywhere.
    'catalog-database' = 'bronze',
    'catalog-table' = 'raw_transactions',
    'format-version' = '2',
    'write.upsert.enabled' = 'true'
);
