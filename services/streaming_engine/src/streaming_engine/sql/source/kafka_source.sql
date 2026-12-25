-- Source: the transaction_v2 Avro contract on transactions.raw.
--
-- src_node / dst_node are computed columns, not raw fields: node identity is
-- (bank, account). Account numbers repeat across banks in this dataset, so an
-- account id alone is not a graph node — keying velocity state on it would merge
-- two distinct accounts' behaviour into one.
--
-- Watermark: the producers deliberately inject out-of-order events (a few seconds
-- of simulated network delay). 30 seconds of allowed lateness covers that with
-- room to spare; anything later is dropped from its window, which is exactly the
-- behaviour the late events exist to exercise.
CREATE TABLE raw_transactions (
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

    src_node AS from_bank || '_' || from_account,
    dst_node AS to_bank || '_' || to_account,

    -- Ingestion provenance, for the bronze layer. Bronze is the record of what
    -- arrived; without the partition and offset there is no way to answer "where did
    -- this row come from, and when did we receive it" during an investigation or a
    -- replay. Kafka Connect's S3 sink wrote none of it.
    --
    -- VIRTUAL: read from the record's metadata, never written back to a sink that
    -- selects `*`.
    kafka_partition INT METADATA FROM 'partition' VIRTUAL,
    kafka_offset BIGINT METADATA FROM 'offset' VIRTUAL,
    ingest_time TIMESTAMP_LTZ(3) METADATA FROM 'timestamp' VIRTUAL,

    -- Wall-clock arrival, for the deduplication in views/deduped_transactions.sql.
    -- Ordering the dedup by event_time would keep an arbitrary copy of a duplicate
    -- pair, since both copies carry the same event_time by construction.
    proc_time AS PROCTIME(),

    WATERMARK FOR event_time AS event_time - INTERVAL '30' SECOND
)
WITH (
    'connector' = 'kafka',
    'topic' = 'transactions.raw',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.security.protocol' = '${KAFKA_SECURITY_PROTOCOL}',
    'properties.sasl.mechanism' = '${KAFKA_SASL_MECHANISM}',
    'properties.sasl.jaas.config' = '${KAFKA_SASL_JAAS_CONFIG}',
    'properties.group.id' = 'flink-fraud-group',
    -- latest-offset, not earliest: checkpoints are on the container's local disk, which
    -- doesn't survive a restart, so every crash-loop restart would otherwise replay from
    -- the topic's start again. A single non-Avro record from early testing sat at
    -- partition 0 offset 0 and poison-pilled every restart forever (Unknown data format,
    -- magic number mismatch) until this was found live. A real-time fraud pipeline wants
    -- new transactions from now, not a backlog replay, so this is also the correct
    -- semantic choice, not just a workaround.
    'scan.startup.mode' = 'latest-offset',
    'format' = 'avro-confluent',
    'avro-confluent.schema-registry.url' = '${SCHEMA_REGISTRY_URL}'
);
