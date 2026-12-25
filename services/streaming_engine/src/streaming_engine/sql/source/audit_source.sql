-- The scoring API's audit trail: one JSON event per decision, on
-- `fraud.decisions.audit`. Every decision, including the approvals — an approval that
-- turns out to be laundering is the case an investigator most needs to replay.
--
-- Schema is a subset of libs/fincrime_core/src/fincrime_core/contracts/decision.py; other fields are ignored.
--
-- TIMESTAMP_LTZ, because the producer writes UTC with a trailing Z. Flink parses that into a
-- plain TIMESTAMP as NULL, silently, since ignore-parse-errors is on.
--
-- `timestamp` is quoted because it is a reserved word; the insert aliases it to
-- decided_at. `feature_snapshot` is kept as a map rather than flattened: the 15
-- model features can change between model versions, and a schema migration per
-- retrain is not a price worth paying for a column-per-feature audit table.
CREATE TABLE raw_audit_events (
    transaction_id      STRING,
    sender_node         STRING,
    receiver_node       STRING,
    decision            STRING,
    risk_score          DOUBLE,
    feature_snapshot    MAP<STRING, DOUBLE>,
    `timestamp`         TIMESTAMP_LTZ(3),
    event_type          STRING
)
WITH (
    'connector' = 'kafka',
    'topic' = 'fraud.decisions.audit',
    'properties.bootstrap.servers' = 'broker:29092',
    'properties.group.id' = 'flink-audit-sink',
    -- Audit records are the compliance trail. Starting at `latest` on a fresh
    -- deployment would silently discard whatever the topic still held.
    'scan.startup.mode' = 'earliest-offset',
    'format' = 'json',
    'json.timestamp-format.standard' = 'ISO-8601',
    -- A single malformed event must not kill the job and stall the audit trail.
    'json.ignore-parse-errors' = 'true'
);
