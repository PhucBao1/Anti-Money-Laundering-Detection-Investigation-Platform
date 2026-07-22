-- Every window, including LOW_RISK: the alerting topic is also how the live dashboard
-- knows an account is quiet. Only the alerts are persisted to Iceberg.
INSERT INTO velocity_alerts_sink
SELECT account, window_start, window_end,
       tx_count_1h, total_amount_1h, distinct_receivers_1h, cross_bank_ratio_1h,
       fraud_risk
FROM sender_alerts;