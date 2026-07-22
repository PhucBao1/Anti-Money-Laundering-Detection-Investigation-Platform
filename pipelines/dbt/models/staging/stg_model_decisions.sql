-- Model decisions from the scoring API's audit trail (gold.fraud_audit), landed by
-- the Flink audit sink.
--
-- feature_snapshot stays a map here. Flattening it into 15 columns would force a
-- schema migration every time the model's feature set changes, and the whole point
-- of an audit record is that it holds what the model actually saw at that moment,
-- not what today's model would see.
WITH source AS (
    SELECT * FROM {{ source('lakehouse', 'fraud_audit') }}
)

SELECT
    CAST(transaction_id AS VARCHAR(64))     AS transaction_id,
    CAST(sender_node AS VARCHAR(64))        AS sender_node,
    CAST(receiver_node AS VARCHAR(64))      AS receiver_node,

    CAST(decision AS VARCHAR(10))           AS decision,
    CAST(risk_score AS DECIMAL(9, 6))       AS risk_score,

    feature_snapshot,

    CAST(decided_at AS TIMESTAMP)           AS decided_at,
    DATE(decided_at)                        AS decided_date

FROM source
WHERE transaction_id IS NOT NULL
  AND decision IN ('BLOCK', 'REVIEW', 'APPROVE')
