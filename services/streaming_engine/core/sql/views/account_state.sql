-- Running money-flow state per account: the four features the model leans on hardest.
--
-- WHY THIS EXISTS
-- The same four numbers already reach Redis through `feast materialize`, which runs
-- once a day. So at training time `src_outdeg` was the account's exact count of
-- PRIOR transfers, and at serving time it was the count as of last night. An account
-- moving forty transfers a day was scored with a degree tens of units stale. Same
-- feature definition, different freshness — and these are the four highest-ranked
-- features by `feature_importances_`.
--
-- This view keeps the state current to the last event Flink processed. Feast keeps
-- doing the daily materialise, which now serves only as a backfill and as the source
-- of offline training data.
--
-- NOT A WINDOW. `GROUP BY account` with no HOP/TUMBLE is an unbounded aggregate: it
-- never closes, never expires, and emits an updated row on every input. Nothing is
-- dropped for lateness, because there is no watermark to be late against. The cost
-- is unbounded keyed state — one entry per account, ~2.09M accounts at full scale,
-- which is what `state.ttl` on the job is for.
--
-- ONE ROW PER ACCOUNT, not two. An account sends and receives; the union below folds
-- both roles into a single key, so the sink emits one state row rather than forcing
-- serving to read two.
CREATE VIEW account_state AS
SELECT
    account,
    SUM(sent_count)         AS out_degree,
    SUM(sent_amount)        AS out_amount,
    SUM(received_count)     AS in_degree,
    SUM(received_amount)    AS in_amount
FROM (
    SELECT src_node AS account,
           CAST(1 AS BIGINT) AS sent_count, amount_paid AS sent_amount,
           CAST(0 AS BIGINT) AS received_count, CAST(0.0 AS DOUBLE) AS received_amount
    FROM deduped_transactions

    UNION ALL

    SELECT dst_node AS account,
           CAST(0 AS BIGINT) AS sent_count, CAST(0.0 AS DOUBLE) AS sent_amount,
           CAST(1 AS BIGINT) AS received_count, amount_received AS received_amount
    FROM deduped_transactions
)
GROUP BY account;
