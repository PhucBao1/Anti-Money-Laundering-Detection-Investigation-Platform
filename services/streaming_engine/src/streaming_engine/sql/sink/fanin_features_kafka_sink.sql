-- Online path: receiver fan-in -> Kafka -> feature_materializer -> Redis.
-- Same account key as velocity, disjoint hash fields.
CREATE TABLE fanin_features_sink (
    account                     STRING,
    window_start                TIMESTAMP(3),
    window_end                  TIMESTAMP(3),

    tx_count_in_1h              BIGINT,
    total_amount_in_1h          DOUBLE,
    avg_amount_in_1h            DOUBLE,

    distinct_senders_1h         BIGINT,
    distinct_sender_banks_1h    BIGINT
)
WITH (
    'connector' = 'kafka',
    'topic' = 'fraud.fanin.features',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.security.protocol' = '${KAFKA_SECURITY_PROTOCOL}',
    'properties.sasl.mechanism' = '${KAFKA_SASL_MECHANISM}',
    'properties.sasl.jaas.config' = '${KAFKA_SASL_JAAS_CONFIG}',
    'format' = 'json',
    'json.timestamp-format.standard' = 'ISO-8601',
    'sink.partitioner' = 'fixed'
);
