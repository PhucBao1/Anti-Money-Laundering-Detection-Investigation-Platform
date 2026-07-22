-- Silver -> staging. Column names follow the AML contract; the old aliases
-- (tx_id, account_id, tx_amount) hid which schema this really was.
--
-- Node identity is (bank, account): account numbers repeat across banks, so a
-- bare account number is not a key. bronze_to_silver.py already materialises
-- src_node / dst_node.
WITH source_data AS (
    SELECT * FROM {{ source('lakehouse', 'silver_transactions') }}
)

SELECT
    CAST(transaction_id AS VARCHAR(64))     AS transaction_id,
    CAST(event_time AS TIMESTAMP)           AS event_time,

    CAST(src_node AS VARCHAR(64))           AS src_node,
    CAST(dst_node AS VARCHAR(64))           AS dst_node,
    CAST(from_bank AS VARCHAR(32))          AS from_bank,
    CAST(to_bank AS VARCHAR(32))            AS to_bank,

    CAST(amount_paid AS DECIMAL(20, 2))     AS amount_paid,
    CAST(amount_received AS DECIMAL(20, 2)) AS amount_received,
    CAST(pay_currency AS VARCHAR(32))       AS pay_currency,
    CAST(recv_currency AS VARCHAR(32))      AS recv_currency,
    CAST(payment_format AS VARCHAR(32))     AS payment_format,

    CAST(is_laundering AS BOOLEAN)          AS is_laundering,

    -- Structural flags, not model features: these exist so an analyst can slice.
    (from_bank <> to_bank)                  AS is_cross_bank,
    (src_node = dst_node)                   AS is_self_transfer,
    (pay_currency <> recv_currency)         AS is_currency_conversion,

    -- Amounts are USD. The bands are for reporting, not for scoring.
    CASE
        WHEN amount_paid > 1000000 THEN 'high_value'
        WHEN amount_paid > 100000  THEN 'medium_value'
        ELSE 'low_value'
    END AS amount_band

FROM source_data
