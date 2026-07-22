-- Offline path: the same sender velocity rows, landed in Iceberg.
--
-- Why keep a copy at all: the online store holds only the CURRENT window (Redis,
-- 5-minute TTL). Training needs the windowed features as they were at each past
-- event time. Recomputing them in Spark from silver would be a second, drifting
-- implementation of the same definition; persisting Flink's own output means the
-- model trains on exactly the values serving will see.
--
-- Columns must stay identical to velocity_features_sink — both read the single
-- `sender_velocity_1h` view.
CREATE TABLE velocity_features_iceberg (
    account                 STRING,
    window_start            TIMESTAMP(3),
    window_end              TIMESTAMP(3),

    tx_count_1h             BIGINT,
    total_amount_1h         DOUBLE,
    avg_amount_1h           DOUBLE,
    max_amount_1h           DOUBLE,

    distinct_receivers_1h   BIGINT,
    distinct_banks_1h       BIGINT,
    cross_bank_ratio_1h     DOUBLE,

    -- (account, window_end) identifies one HOP window for one account.
    PRIMARY KEY (account, window_end) NOT ENFORCED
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
    'catalog-database' = 'gold_serving',
    'catalog-table' = 'velocity_features',
    'format-version' = '2',
    -- Append is not safe here. Flink's Kafka sinks default to at-least-once, and on
    -- recovery the job replays from its last checkpoint and re-emits windows it had
    -- already written. An append-only Iceberg sink would then hold the same window
    -- twice — and this table is the OFFLINE copy the model trains on, so the
    -- duplicates would silently reweight the training set.
    'write.upsert.enabled' = 'true'
);
