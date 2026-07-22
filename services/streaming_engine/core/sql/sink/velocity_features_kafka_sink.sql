-- Online path: sender velocity -> Kafka -> feature_materializer -> Redis.
--
-- The previous version of this job created this table and then never inserted into
-- it: the velocity INSERT targeted the Iceberg table instead. The topic stayed
-- empty, the materializer consumed nothing, Redis held no velocity features, and
-- every scoring request silently fell back to defaults.
CREATE TABLE velocity_features_sink (
    account                 STRING,
    window_start            TIMESTAMP(3),
    window_end              TIMESTAMP(3),

    tx_count_1h             BIGINT,
    total_amount_1h         DOUBLE,
    avg_amount_1h           DOUBLE,
    max_amount_1h           DOUBLE,

    distinct_receivers_1h   BIGINT,
    distinct_banks_1h       BIGINT,
    cross_bank_ratio_1h     DOUBLE
)
WITH (
    'connector' = 'kafka',
    'topic' = 'fraud.velocity.features',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.security.protocol' = '${KAFKA_SECURITY_PROTOCOL}',
    'properties.sasl.mechanism' = '${KAFKA_SASL_MECHANISM}',
    'properties.sasl.jaas.config' = '${KAFKA_SASL_JAAS_CONFIG}',
    'format' = 'json',
    'json.timestamp-format.standard' = 'ISO-8601',
    'sink.partitioner' = 'fixed'
);
