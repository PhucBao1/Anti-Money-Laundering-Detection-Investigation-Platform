{{ config(materialized='table') }}

WITH transactions AS (
    SELECT * FROM {{ ref('stg_transactions') }}
)

SELECT
    payment_format,
    DATE(event_time)                                            AS report_date,

    COUNT(*)                                                    AS total_transactions,
    SUM(amount_paid)                                            AS total_amount,
    AVG(amount_paid)                                            AS avg_amount,

    SUM(CASE WHEN is_laundering THEN 1 ELSE 0 END)              AS laundering_transactions,
    ROUND(SUM(CASE WHEN is_laundering THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 4)
                                                                AS laundering_rate_pct,

    -- A format whose payments nearly always cross an institution boundary is doing
    -- something structurally different from one that mostly stays in-bank.
    ROUND(SUM(CASE WHEN is_cross_bank THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2)
                                                                AS cross_bank_pct

FROM transactions
GROUP BY payment_format, DATE(event_time)