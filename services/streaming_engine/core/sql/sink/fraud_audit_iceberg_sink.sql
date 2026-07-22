-- Durable audit trail: gold.fraud_audit.
--
-- Why it must exist. Every scoring decision was published to Kafka and nowhere
-- else, so once the topic's retention window passed there was no record of what the
-- model decided or on which features. Three dbt models selected from a `fraud_audit`
-- table that nothing wrote.
--
-- Why it matters more than it sounds. Laundering labels arrive weeks after the
-- transaction. Measuring model performance means joining yesterday's decisions to
-- today's labels — which requires yesterday's decisions to still be there.
--
-- UPSERT, not append. Kafka is at-least-once and Flink replays from the last
-- checkpoint on recovery; an append-only sink would write a decision twice and
-- quietly halve every precision number computed downstream. The primary key gives
-- Iceberg the equality field to delete-then-insert on. Requires format-version 2.
CREATE TABLE fraud_audit_iceberg (
    transaction_id      STRING,
    sender_node         STRING,
    receiver_node       STRING,
    decision            STRING,
    risk_score          DOUBLE,
    feature_snapshot    MAP<STRING, DOUBLE>,
    decided_at          TIMESTAMP(3),
    event_type          STRING,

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
    'catalog-database' = 'gold',
    'catalog-table' = 'fraud_audit',
    'format-version' = '2',
    'write.upsert.enabled' = 'true'
);
