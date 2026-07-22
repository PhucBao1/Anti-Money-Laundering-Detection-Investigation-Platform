-- Daily laundering rollup. Replaces fct_daily_fraud_stats.
--
-- `laundering_rate_pct` is a per-DAY KPI over all accounts, and no model reads this
-- table. Aggregating the same label per ACCOUNT and feeding it back as a feature is
-- the leak that took the old model to a fake ROC-AUC of 0.90.
{{ config(materialized='table') }}

WITH transactions AS (
    SELECT * FROM {{ ref('stg_transactions') }}
)

SELECT
    DATE(event_time)                                            AS report_date,

    COUNT(*)                                                    AS total_transactions,
    SUM(amount_paid)                                            AS total_amount,

    SUM(CASE WHEN is_laundering THEN 1 ELSE 0 END)              AS laundering_transactions,
    SUM(CASE WHEN is_laundering THEN amount_paid ELSE 0 END)    AS laundering_amount,

    -- Four decimals, not two: the base rate is ~0.1%, so ROUND(..., 2) would report
    -- most days as 0.00 and the chart would look like a flat line at zero.
    ROUND(SUM(CASE WHEN is_laundering THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 4)
                                                                AS laundering_rate_pct,

    -- Typology context, so a spike in the rate can be read against how money moved.
    SUM(CASE WHEN is_cross_bank THEN 1 ELSE 0 END)              AS cross_bank_transactions,
    SUM(CASE WHEN is_currency_conversion THEN 1 ELSE 0 END)     AS currency_conversions,
    SUM(CASE WHEN is_self_transfer THEN 1 ELSE 0 END)           AS self_transfers,

    COUNT(DISTINCT src_node)                                    AS active_senders,
    COUNT(DISTINCT dst_node)                                    AS active_receivers

FROM transactions
GROUP BY DATE(event_time)
