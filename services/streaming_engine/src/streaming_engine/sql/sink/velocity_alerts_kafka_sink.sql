-- Velocity alerts -> Kafka, for whatever pages an analyst and for the live dashboard.
--
-- Carries every window, including LOW_RISK: the dashboard needs to know an account is
-- quiet. Only the alerting windows are persisted (see alerts_to_iceberg.sql).
CREATE TABLE velocity_alerts_sink (
    account         STRING,
    window_start    TIMESTAMP(3),
    window_end      TIMESTAMP(3),

    tx_count_1h             BIGINT,
    total_amount_1h         DOUBLE,
    distinct_receivers_1h   BIGINT,
    cross_bank_ratio_1h     DOUBLE,

    fraud_risk      STRING
)
WITH (
    'connector' = 'kafka',
    'topic' = 'fraud.alerts.velocity',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.security.protocol' = '${KAFKA_SECURITY_PROTOCOL}',
    'properties.sasl.mechanism' = '${KAFKA_SASL_MECHANISM}',
    'properties.sasl.jaas.config' = '${KAFKA_SASL_JAAS_CONFIG}',
    'format' = 'json',
    'json.timestamp-format.standard' = 'ISO-8601'
);