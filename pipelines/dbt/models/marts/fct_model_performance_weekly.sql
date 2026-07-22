-- Weekly model performance: decisions joined to the labels that arrived later.
--
-- This is the model that could not exist before the audit sink. A decision lived
-- only on a Kafka topic; once its retention window passed there was nothing left to
-- join a label to. Laundering is confirmed weeks after the transaction, so measuring
-- the model at all requires the decision to still be on disk.
--
-- Reported metrics are the ones an investigations team lives with. Accuracy is
-- absent on purpose: at a ~0.1% base rate, approving everything scores 99.9%.
{{ config(materialized='table') }}

WITH decisions AS (
    SELECT * FROM {{ ref('stg_model_decisions') }}
),

labels AS (
    SELECT transaction_id, is_laundering
    FROM {{ ref('stg_transactions') }}
),

-- INNER JOIN: a decision whose label has not arrived yet cannot be scored, and
-- counting it as a negative would understate recall for every recent week.
scored AS (
    SELECT
        DATE_TRUNC('week', d.decided_at)                    AS week_start,
        d.decision,
        d.risk_score,
        l.is_laundering
    FROM decisions d
    JOIN labels l ON d.transaction_id = l.transaction_id
)

SELECT
    week_start,

    COUNT(*)                                                        AS decisions_scored,
    SUM(CASE WHEN decision = 'BLOCK' THEN 1 ELSE 0 END)             AS blocked,
    SUM(CASE WHEN decision = 'REVIEW' THEN 1 ELSE 0 END)            AS sent_to_review,
    SUM(CASE WHEN is_laundering THEN 1 ELSE 0 END)                  AS laundering_cases,

    -- Of what we blocked, how much was really laundering.
    ROUND(
        SUM(CASE WHEN decision = 'BLOCK' AND is_laundering THEN 1 ELSE 0 END) * 1.0
        / NULLIF(SUM(CASE WHEN decision = 'BLOCK' THEN 1 ELSE 0 END), 0), 4
    )                                                               AS block_precision,

    -- Of the laundering that happened, how much we blocked.
    ROUND(
        SUM(CASE WHEN decision = 'BLOCK' AND is_laundering THEN 1 ELSE 0 END) * 1.0
        / NULLIF(SUM(CASE WHEN is_laundering THEN 1 ELSE 0 END), 0), 4
    )                                                               AS block_recall,

    -- Laundering that sailed through. The number the compliance officer asks for.
    SUM(CASE WHEN decision = 'APPROVE' AND is_laundering THEN 1 ELSE 0 END)
                                                                    AS missed_laundering,

    -- The analyst's workload: what fraction of traffic needs a human.
    ROUND(
        SUM(CASE WHEN decision IN ('BLOCK', 'REVIEW') THEN 1 ELSE 0 END) * 1.0
        / COUNT(*), 6
    )                                                               AS alert_rate,

    AVG(risk_score)                                                 AS avg_risk_score

FROM scored
GROUP BY week_start
