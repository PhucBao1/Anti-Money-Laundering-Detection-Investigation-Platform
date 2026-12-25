-- Straight projection: no window, no filter, no watermark. Bronze keeps every row
-- that arrived, including the late ones the windowed views drop.
--
-- src_node/dst_node are deliberately absent: they are derived (bank || '_' || account)
-- and silver recomputes them. Bronze stores what came off the wire, and nothing else.
INSERT INTO lakehouse.bronze.raw_transactions
SELECT
    transaction_id,
    event_time,
    from_bank,
    from_account,
    to_bank,
    to_account,
    amount_paid,
    pay_currency,
    amount_received,
    recv_currency,
    payment_format,
    is_laundering,
    kafka_partition,
    kafka_offset,
    ingest_time
FROM raw_transactions;
