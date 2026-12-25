-- Every decision, kept beyond the topic's retention: labels arrive weeks later, and measuring the
-- model means joining them to the decisions made at the time.
CREATE TABLE IF NOT EXISTS lakehouse.gold.fraud_audit (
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
    'format-version' = '2',
    -- Flink replays from its last checkpoint after a restart; appending would double every row.
    'write.upsert.enabled' = 'true'
);
