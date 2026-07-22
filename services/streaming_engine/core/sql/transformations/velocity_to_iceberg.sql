-- Offline training path. Same view, same numbers.
INSERT INTO velocity_features_iceberg
SELECT account, window_start, window_end,
       tx_count_1h, total_amount_1h, avg_amount_1h, max_amount_1h,
       distinct_receivers_1h, distinct_banks_1h, cross_bank_ratio_1h
FROM sender_velocity_1h;
