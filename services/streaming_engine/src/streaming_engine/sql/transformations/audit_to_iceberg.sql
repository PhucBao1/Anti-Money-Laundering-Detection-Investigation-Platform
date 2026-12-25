-- The topic also carries shadow scores, which are not decisions and must not be
-- counted as such. `event_type` is the discriminator.
INSERT INTO lakehouse.gold.fraud_audit
SELECT
    transaction_id,
    sender_node,
    receiver_node,
    decision,
    risk_score,
    feature_snapshot,
    CAST(`timestamp` AS TIMESTAMP(3)) AS decided_at,
    event_type
FROM raw_audit_events
WHERE event_type = 'audit'
  AND transaction_id IS NOT NULL;
