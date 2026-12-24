-- Sender-side velocity over a 1-hour sliding window, advanced every 5 minutes.
--
-- WHY ONE HOUR, NOT ONE MINUTE. The previous job used a 1-minute window because
-- the old dataset was card-fraud shaped: a stolen card is drained in seconds. AML
-- typologies are not. STACK and CYCLE chain accounts across hours; GATHER-SCATTER
-- funnels into a hub and fans out again. A one-minute window sees a single hop and
-- reports a count of 1 for every account, which carries no information at all.
--
-- WHY A VIEW. Both the Kafka sink (online serving) and the Iceberg sink (offline
-- training) read this one definition. Computing the aggregate twice, once per
-- sink, is how train/serve skew starts.
--
-- distinct_receivers_1h is fan-out: the SCATTER half of gather-scatter.
-- cross_bank_ratio_1h is how much of the money leaves the originating bank —
-- laundering moves across institutions, ordinary business mostly does not.
CREATE VIEW sender_velocity_1h AS
SELECT
    src_node AS account,
    window_start,
    window_end,

    COUNT(*)                            AS tx_count_1h,
    SUM(amount_paid)                    AS total_amount_1h,
    AVG(amount_paid)                    AS avg_amount_1h,
    MAX(amount_paid)                    AS max_amount_1h,

    COUNT(DISTINCT dst_node)            AS distinct_receivers_1h,
    COUNT(DISTINCT to_bank)             AS distinct_banks_1h,

    CAST(SUM(CASE WHEN from_bank <> to_bank THEN 1 ELSE 0 END) AS DOUBLE)
        / COUNT(*)                      AS cross_bank_ratio_1h

FROM TABLE(
    HOP(
        TABLE deduped_transactions,
        DESCRIPTOR(event_time),
        INTERVAL '5' MINUTES,
        INTERVAL '1' HOUR
    )
)
GROUP BY src_node, window_start, window_end;
