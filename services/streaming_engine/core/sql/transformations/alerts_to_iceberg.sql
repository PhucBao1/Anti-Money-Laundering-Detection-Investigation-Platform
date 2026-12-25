-- Only the alerts. LOW_RISK is the overwhelming majority; persisting it would bury
-- the table under noise and make every downstream count meaningless.
INSERT INTO lakehouse.gold.fraud_alerts
SELECT account, window_start, window_end,
       tx_count_1h, total_amount_1h, distinct_receivers_1h, cross_bank_ratio_1h,
       fraud_risk
FROM sender_alerts
WHERE fraud_risk <> 'LOW_RISK';
