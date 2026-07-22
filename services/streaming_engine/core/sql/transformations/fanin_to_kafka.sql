INSERT INTO fanin_features_sink
SELECT account, window_start, window_end,
       tx_count_in_1h, total_amount_in_1h, avg_amount_in_1h,
       distinct_senders_1h, distinct_sender_banks_1h
FROM receiver_fanin_1h;
