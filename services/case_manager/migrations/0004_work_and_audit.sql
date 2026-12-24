-- Everyone who has signed in, so work can be assigned by name without trusting the caller for the id.
CREATE TABLE staff (
    user_id      TEXT PRIMARY KEY,
    username     TEXT NOT NULL UNIQUE,
    roles        TEXT[] NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Who looked at, changed or was refused what.
CREATE TABLE audit_events (
    event_id   BIGSERIAL PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    actor_id   TEXT NOT NULL,          -- Keycloak's sub, or 'system'
    actor      TEXT NOT NULL,
    action     TEXT NOT NULL,
    result     TEXT NOT NULL DEFAULT 'done' CHECK (result IN ('done', 'denied')),
    -- No foreign key: the log must accept a record about something that does not exist.
    case_id    TEXT,
    party_id   TEXT,
    detail     JSONB NOT NULL DEFAULT '{}'
);
CREATE INDEX audit_events_case ON audit_events (case_id, event_id);
CREATE INDEX audit_events_party ON audit_events (party_id, event_id);
CREATE INDEX audit_events_actor ON audit_events (actor_id, event_id);

CREATE FUNCTION audit_events_are_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only';
END $$;
CREATE TRIGGER audit_events_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION audit_events_are_final();

-- What an investigator thought before, or without, seeing the scores.
CREATE TABLE assessments (
    case_id        TEXT NOT NULL REFERENCES cases,
    user_id        TEXT NOT NULL,
    username       TEXT NOT NULL,
    leaning        TEXT NOT NULL CHECK (leaning IN ('suspicious', 'not_suspicious', 'unsure')),
    reason         TEXT NOT NULL,
    scores_were_visible BOOLEAN NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (case_id, user_id)
);

CREATE TABLE information_requests (
    request_id   TEXT PRIMARY KEY,
    case_id      TEXT NOT NULL REFERENCES cases,
    recipient    TEXT NOT NULL,
    question     TEXT NOT NULL,
    due_at       TIMESTAMPTZ NOT NULL,
    asked_by_id  TEXT NOT NULL,
    asked_by     TEXT NOT NULL,
    asked_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    answer       TEXT,
    answered_at  TIMESTAMPTZ
);
CREATE INDEX information_requests_case ON information_requests (case_id, asked_at);

-- The daily random look below the threshold. See case_manager/sampling.py.
CREATE TABLE sample_candidates (
    day       DATE NOT NULL,
    party_id  TEXT NOT NULL REFERENCES parties,
    draw      DOUBLE PRECISION NOT NULL,
    event     JSONB NOT NULL,
    PRIMARY KEY (day, party_id)
);
CREATE TABLE sample_runs (
    day         DATE PRIMARY KEY,
    requested   INTEGER NOT NULL,
    candidates  INTEGER NOT NULL,
    -- Every selected customer had this chance of being selected.
    probability DOUBLE PRECISION NOT NULL,
    ran_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE sample_selections (
    day       DATE NOT NULL REFERENCES sample_runs,
    party_id  TEXT NOT NULL REFERENCES parties,
    alert_id  TEXT NOT NULL REFERENCES alerts,
    case_id   TEXT NOT NULL REFERENCES cases,
    PRIMARY KEY (day, party_id)
);
