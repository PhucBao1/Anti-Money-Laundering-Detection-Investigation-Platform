-- Bronze: every transaction as it arrived, plus where in Kafka it came from. Nothing is filtered.
-- A row replayed after a restart overwrites itself, so kafka_offset is that of the last delivery.
CREATE TABLE IF NOT EXISTS lakehouse.bronze.raw_transactions (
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

    kafka_partition INT,
    kafka_offset    BIGINT,
    ingest_time     TIMESTAMP_LTZ(3),

    PRIMARY KEY (transaction_id) NOT ENFORCED
)
WITH (
    'format-version' = '2',
    -- Flink replays from its last checkpoint after a restart; appending would double every row.
    'write.upsert.enabled' = 'true'
);
