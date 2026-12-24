-- One row per transaction, whatever Kafka delivers.
--
-- MEASURED, NOT HYPOTHETICAL. Replaying the same 3,000 CSV rows twice put 6,001
-- records on `transactions.raw`. Bronze survived it — `write.upsert.enabled` on the
-- deterministic transaction_id collapsed them back to 3,001 rows. The aggregates did
-- not: `account_state` counted stream RECORDS, so account 070_100428660 reported
-- out_degree = 110 against a true 55, and out_amount 283,332,196 against 141,666,098.
-- Exactly 2.0x on both. `tx_count_1h` was inflated the same way.
--
-- That matters more than it sounds: out_degree and out_amount are two of the four
-- features the model leans on hardest, and they were wrong by a factor of two while
-- everything downstream looked healthy.
--
-- WHERE THE DUPLICATES COME FROM
-- `enable.idempotence` on the producer only dedups broker retries within one producer
-- session. An application that resends after a timeout, a replay for disaster
-- recovery, a backfill — each puts a second copy of the same transaction on the
-- topic. Flink's own checkpoint replay is safe (source offsets and operator state
-- rewind together); everything else is not.
--
-- WHY ROW_NUMBER AND NOT `DISTINCT`
-- This is Flink's deduplication pattern: keep the FIRST row per key by arrival order.
-- It compiles to a keyed operator holding one boolean per transaction_id — not a
-- growing set of rows — and it emits each transaction exactly once, immediately,
-- without waiting for a window to close.
--
-- THE COST: unbounded keyed state, one entry per transaction_id ever seen. Bounded by
-- `table.exec.state.ttl` (set in src/main.py). A duplicate arriving after that TTL is
-- counted twice. The TTL is therefore a statement about how late a replay may be.
CREATE VIEW deduped_transactions AS
SELECT
    transaction_id, event_time,
    from_bank, from_account, to_bank, to_account,
    amount_paid, pay_currency, amount_received, recv_currency,
    payment_format, is_laundering,
    src_node, dst_node
FROM (
    SELECT *,
           ROW_NUMBER() OVER (PARTITION BY transaction_id ORDER BY proc_time ASC) AS row_num
    FROM raw_transactions
)
WHERE row_num = 1;
