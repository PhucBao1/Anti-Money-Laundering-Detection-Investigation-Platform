-- An alert can come from somewhere other than the scorer, which then has no model score.
ALTER TABLE alerts
    ADD COLUMN source TEXT NOT NULL DEFAULT 'scoring' CHECK (source IN ('scoring', 'ring_scan')),
    ALTER COLUMN model_score DROP NOT NULL,
    ALTER COLUMN rule_score DROP NOT NULL;

-- The same transfer can be flagged by the scorer and also close a ring. The constraint kept the
-- name of the table it was created on.
ALTER TABLE alerts DROP CONSTRAINT cases_transaction_id_key;
CREATE UNIQUE INDEX alerts_source_transaction ON alerts (source, transaction_id);
