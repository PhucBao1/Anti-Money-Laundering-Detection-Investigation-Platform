-- Per-account behaviour over the whole history.
--
-- `laundering_tx_count` here is a REPORTING aggregate over completed, labelled
-- transactions — an analyst asking "which accounts were involved". It must never
-- become a model feature: aggregating the label over an account's own rows, then
-- scoring one of those rows, is the leak that produced a fake ROC-AUC of 0.90.
-- The quality gate (pipelines/quality/run_gx_validation.assert_no_label_leakage)
-- keeps such columns out of gold; nothing in dbt feeds the model.
WITH sent AS (
    SELECT
        src_node AS account,
        COUNT(*)                                        AS sent_tx_count,
        SUM(amount_paid)                                AS sent_amount,
        COUNT(DISTINCT dst_node)                        AS distinct_receivers,
        COUNT(DISTINCT to_bank)                         AS distinct_receiver_banks,
        SUM(CASE WHEN is_cross_bank THEN 1 ELSE 0 END)  AS cross_bank_tx_count,
        SUM(CASE WHEN is_laundering THEN 1 ELSE 0 END)  AS laundering_sent_count
    FROM {{ ref('stg_transactions') }}
    GROUP BY src_node
),

received AS (
    SELECT
        dst_node AS account,
        COUNT(*)                                        AS received_tx_count,
        SUM(amount_received)                            AS received_amount,
        COUNT(DISTINCT src_node)                        AS distinct_senders,
        SUM(CASE WHEN is_laundering THEN 1 ELSE 0 END)  AS laundering_received_count
    FROM {{ ref('stg_transactions') }}
    GROUP BY dst_node
)

-- FULL OUTER, not INNER: an account that only ever receives is exactly the shape
-- of a mule, and an inner join would delete it from the report.
SELECT
    COALESCE(s.account, r.account)              AS account,
    COALESCE(s.sent_tx_count, 0)                AS sent_tx_count,
    COALESCE(s.sent_amount, 0)                  AS sent_amount,
    COALESCE(s.distinct_receivers, 0)           AS distinct_receivers,
    COALESCE(s.distinct_receiver_banks, 0)      AS distinct_receiver_banks,
    COALESCE(s.cross_bank_tx_count, 0)          AS cross_bank_tx_count,
    COALESCE(r.received_tx_count, 0)            AS received_tx_count,
    COALESCE(r.received_amount, 0)              AS received_amount,
    COALESCE(r.distinct_senders, 0)             AS distinct_senders,
    COALESCE(s.laundering_sent_count, 0)
        + COALESCE(r.laundering_received_count, 0) AS laundering_tx_count
FROM sent s
FULL OUTER JOIN received r ON s.account = r.account
