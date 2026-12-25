-- Alerts written to Iceberg by the Flink job (gold.fraud_alerts): one row per
-- alerting 1-hour window per account. LOW_RISK windows are not persisted.
--
-- Until now this model selected from a `fraud_alerts` table that nothing wrote —
-- the Flink job only ever published alerts to a Kafka topic. The Iceberg sink was
-- added in services/streaming_engine/src/streaming_engine/sql/sink/fraud_alerts_iceberg_sink.sql.
WITH source AS (
    SELECT * FROM {{ source('lakehouse', 'fraud_alerts') }}
)

SELECT
    CAST(account AS VARCHAR(64))                    AS account,
    CAST(window_start AS TIMESTAMP)                 AS window_start,
    CAST(window_end AS TIMESTAMP)                   AS window_end,
    CAST(fraud_risk AS VARCHAR(16))                 AS fraud_risk,

    CAST(tx_count_1h AS BIGINT)                     AS tx_count_1h,
    CAST(total_amount_1h AS DECIMAL(20, 2))         AS total_amount_1h,
    CAST(distinct_receivers_1h AS BIGINT)           AS distinct_receivers_1h,
    CAST(cross_bank_ratio_1h AS DECIMAL(5, 4))      AS cross_bank_ratio_1h,

    DATE(window_end)                                AS alert_date

FROM source
WHERE account IS NOT NULL
  AND window_end IS NOT NULL
