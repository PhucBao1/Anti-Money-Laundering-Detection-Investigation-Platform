-- Alert classification, defined once. Both the Kafka sink (paging an analyst) and
-- the Iceberg sink (the warehouse's record of what was alerted) select from it;
-- duplicating the CASE would let the alert an analyst saw drift away from the alert
-- the report counts.
--
-- The thresholds encode typologies, not a single "big amount":
--   SCATTER  — one account paying many distinct counterparties within the hour.
--   LAYERING — money crossing banks on nearly every transaction.
-- Amounts are USD.
CREATE VIEW sender_alerts AS
SELECT
    account, window_start, window_end,
    tx_count_1h, total_amount_1h, distinct_receivers_1h, cross_bank_ratio_1h,
    CASE
        WHEN distinct_receivers_1h >= 10 AND cross_bank_ratio_1h > 0.8 THEN 'HIGH_RISK'
        WHEN tx_count_1h >= 20 AND total_amount_1h > 1000000 THEN 'HIGH_RISK'
        WHEN distinct_receivers_1h >= 5 OR total_amount_1h > 500000 THEN 'MEDIUM_RISK'
        ELSE 'LOW_RISK'
    END AS fraud_risk
FROM sender_velocity_1h;
