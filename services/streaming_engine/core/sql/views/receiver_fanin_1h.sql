-- Receiver-side fan-in over the same 1-hour sliding window.
--
-- This is the half the old job never had: it only ever aggregated by sender. A
-- mule account is defined by what flows INTO it — many distinct senders, from many
-- distinct banks, in a short window (the GATHER in gather-scatter). No sender-side
-- feature can see that, because each individual sender looks unremarkable.
--
-- Keyed on dst_node, so the same account appears here as a receiver and in
-- sender_velocity_1h as a sender. Both write to Redis under the same account key,
-- into disjoint hash fields.
CREATE VIEW receiver_fanin_1h AS
SELECT
    dst_node AS account,
    window_start,
    window_end,

    COUNT(*)                     AS tx_count_in_1h,
    SUM(amount_received)         AS total_amount_in_1h,
    AVG(amount_received)         AS avg_amount_in_1h,

    COUNT(DISTINCT src_node)     AS distinct_senders_1h,
    COUNT(DISTINCT from_bank)    AS distinct_sender_banks_1h

FROM TABLE(
    HOP(
        TABLE deduped_transactions,
        DESCRIPTOR(event_time),
        INTERVAL '5' MINUTES,
        INTERVAL '1' HOUR
    )
)
GROUP BY dst_node, window_start, window_end;
