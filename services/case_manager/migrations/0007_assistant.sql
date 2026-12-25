-- Work for the assistant. The worker takes `queued` rows; nothing else waits for it.
CREATE TABLE assistant_runs (
    run_id       TEXT PRIMARY KEY,
    case_id      TEXT NOT NULL REFERENCES cases,
    task         TEXT NOT NULL CHECK (task IN ('brief', 'question', 'report')),
    question     TEXT,
    status       TEXT NOT NULL DEFAULT 'queued'
                     CHECK (status IN ('queued', 'running', 'done', 'failed', 'stopped')),
    -- Why there is no answer: no_grounded_answer, over_budget, unavailable, leak.
    failure      TEXT,
    result       JSONB,
    -- What the fixed checks rejected, in masked form.
    rejections   JSONB NOT NULL DEFAULT '[]',
    attempts     INTEGER NOT NULL DEFAULT 0,
    model        TEXT,
    prompt       TEXT,
    -- Hash of the evidence the answer rests on, to say when it is out of date.
    evidence     TEXT,
    asked_by_id  TEXT NOT NULL,
    asked_by     TEXT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    started_at   TIMESTAMPTZ,
    finished_at  TIMESTAMPTZ
);
CREATE INDEX assistant_runs_case ON assistant_runs (case_id, created_at);
CREATE INDEX assistant_runs_waiting ON assistant_runs (created_at)
    WHERE status IN ('queued', 'running');
-- Pressing the button twice does not pay twice.
CREATE UNIQUE INDEX assistant_runs_one_at_a_time ON assistant_runs (case_id, task)
    WHERE status IN ('queued', 'running') AND task <> 'question';

-- One row per call to the provider. `usd` holds the worst case until the answer arrives.
CREATE TABLE assistant_calls (
    call_id           BIGSERIAL PRIMARY KEY,
    at                TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    run_id            TEXT,
    model             TEXT NOT NULL,
    usd               NUMERIC(12, 8) NOT NULL,
    settled           BOOLEAN NOT NULL DEFAULT FALSE,
    input_tokens      INTEGER,
    cached_tokens     INTEGER,
    output_tokens     INTEGER,
    seconds           DOUBLE PRECISION
);
CREATE INDEX assistant_calls_at ON assistant_calls (at);
CREATE INDEX assistant_calls_run ON assistant_calls (run_id);

-- What a person wrote or picked in the report. The rest is filled in from the case.
CREATE TABLE case_reports (
    case_id    TEXT PRIMARY KEY REFERENCES cases,
    revision   INTEGER NOT NULL DEFAULT 1,
    content    JSONB NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- The whole report as it was submitted: this is what the two approvers sign.
    submitted  JSONB
);
