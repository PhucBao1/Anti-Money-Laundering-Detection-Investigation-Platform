-- The transfer behind the case, and what the scorer could not read. Nullable: cases opened
-- before this migration never recorded them.
ALTER TABLE cases
    ADD COLUMN IF NOT EXISTS model_risk       DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS event_time       TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS amount_paid      NUMERIC,
    ADD COLUMN IF NOT EXISTS pay_currency     TEXT,
    ADD COLUMN IF NOT EXISTS amount_received  NUMERIC,
    ADD COLUMN IF NOT EXISTS recv_currency    TEXT,
    ADD COLUMN IF NOT EXISTS payment_format   TEXT,
    ADD COLUMN IF NOT EXISTS missing_features JSONB NOT NULL DEFAULT '[]';
