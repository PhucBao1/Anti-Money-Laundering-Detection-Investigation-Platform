-- The sender velocity rows kept for training: Redis holds only the current window. The columns must
-- match velocity_features_sink, so the model trains on what serving sees.
CREATE TABLE IF NOT EXISTS lakehouse.gold_serving.velocity_features (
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
    'format-version' = '2',
    -- Flink replays from its last checkpoint after a restart; appending would double every row.
    'write.upsert.enabled' = 'true'
);
