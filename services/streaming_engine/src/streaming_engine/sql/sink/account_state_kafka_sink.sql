-- Running account state -> Kafka -> feature_materializer -> Redis.
--
-- `upsert-kafka`, not `kafka`. An unbounded GROUP BY emits a CHANGELOG: every new
-- transaction retracts the account's previous row and appends an updated one. The
-- plain kafka connector only accepts append-only streams and would fail the job with
--     Table sink doesn't support consuming update changes
-- upsert-kafka keys each record by the primary key and writes the latest value,
-- which is exactly the semantics Redis wants. A retraction becomes a tombstone.
--
-- The topic should be compacted (cleanup.policy=compact): the state is a snapshot
-- per key, not a log of events, and a rebuild of the materializer should replay one
-- record per account rather than one per transaction.
CREATE TABLE account_state_sink (
    account     STRING,
    out_degree  BIGINT,
    out_amount  DOUBLE,
    in_degree   BIGINT,
    in_amount   DOUBLE,

    PRIMARY KEY (account) NOT ENFORCED
)
WITH (
    'connector' = 'upsert-kafka',
    'topic' = 'fraud.account.state',
    'properties.bootstrap.servers' = '${KAFKA_BOOTSTRAP_SERVERS}',
    'properties.security.protocol' = '${KAFKA_SECURITY_PROTOCOL}',
    'properties.sasl.mechanism' = '${KAFKA_SASL_MECHANISM}',
    'properties.sasl.jaas.config' = '${KAFKA_SASL_JAAS_CONFIG}',
    'key.format' = 'raw',
    'value.format' = 'json',
    'value.json.timestamp-format.standard' = 'ISO-8601'
);
