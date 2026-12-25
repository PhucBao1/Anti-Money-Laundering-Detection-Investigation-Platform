-- Velocity alerts, for dbt reports. The Kafka topic keeps them only for its retention period.
CREATE TABLE IF NOT EXISTS lakehouse.gold.fraud_alerts (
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
    'format-version' = '2',
    -- Flink replays from its last checkpoint after a restart; appending would double every row.
    'write.upsert.enabled' = 'true'
);
