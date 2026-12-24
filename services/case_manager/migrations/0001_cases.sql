CREATE TABLE IF NOT EXISTS cases (
    case_id           TEXT PRIMARY KEY,
    transaction_id    TEXT NOT NULL UNIQUE,

    sender_node       TEXT NOT NULL,
    receiver_node     TEXT NOT NULL,
    decision          TEXT NOT NULL,
    risk_score        DOUBLE PRECISION NOT NULL,
    model_score       DOUBLE PRECISION NOT NULL,
    rule_score        DOUBLE PRECISION NOT NULL,

    -- JSONB because the feature set changes with each model version.
    rule_hits         JSONB NOT NULL DEFAULT '[]',
    top_features      JSONB NOT NULL DEFAULT '[]',
    feature_snapshot  JSONB NOT NULL DEFAULT '{}',

    -- Attached after the decision; both are optional.
    ring              JSONB,
    llm_triage        JSONB,

    decided_at        TIMESTAMPTZ NOT NULL,

    status            TEXT NOT NULL DEFAULT 'open',
    assignee          TEXT,
    outcome           TEXT,
    outcome_notes     TEXT,

    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    closed_at         TIMESTAMPTZ
);

-- The analyst queue: open cases, worst first.
CREATE INDEX IF NOT EXISTS cases_queue
    ON cases (status, risk_score DESC) WHERE status <> 'closed';

-- Cases closed with a verdict, read as training labels.
CREATE INDEX IF NOT EXISTS cases_labelled
    ON cases (outcome, closed_at) WHERE outcome IS NOT NULL;

CREATE INDEX IF NOT EXISTS cases_sender ON cases (sender_node);
