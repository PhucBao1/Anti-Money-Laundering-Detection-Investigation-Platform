-- The topic also carries shadow scores, which are not decisions and must not be
-- counted as such. `event_type` is the discriminator.
INSERT INTO fraud_audit_iceberg
SELECT
    transaction_id,
    sender_node,
    receiver_node,
    decision,
    risk_score,
    feature_snapshot,
    `timestamp` AS decided_at,
    event_type
FROM raw_audit_events
WHERE event_type = 'audit'
  AND transaction_id IS NOT NULL;
