-- Alerts landed in Iceberg so the warehouse can report on them.
--
-- Without this the alerts existed only on a Kafka topic with a retention window,
-- and dbt's `stg_fraud_alerts` selected from a table nothing ever wrote.
CREATE TABLE fraud_alerts_iceberg (
    account         STRING,
    window_start    TIMESTAMP(3),
    window_end      TIMESTAMP(3),

    tx_count_1h             BIGINT,
    total_amount_1h         DOUBLE,
    distinct_receivers_1h   BIGINT,
    cross_bank_ratio_1h     DOUBLE,

    fraud_risk      STRING,

    -- One alert per account per window.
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
    'catalog-database' = 'gold',
    'catalog-table' = 'fraud_alerts',
    'format-version' = '2',
    -- Append would double-count every alert after a Flink restart: the job replays
    -- from its last checkpoint and re-emits windows it had already written. dbt's
    -- fct_model_performance_weekly counts rows from here, so a restart would inflate
    -- the alert volume an analyst is judged on.
    'write.upsert.enabled' = 'true'
);
