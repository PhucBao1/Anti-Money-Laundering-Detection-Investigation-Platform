-- One row per flagged transfer becomes an alert. A case now gathers a customer's alerts.
ALTER TABLE cases RENAME TO alerts;
ALTER TABLE alerts RENAME COLUMN case_id TO alert_id;
ALTER INDEX IF EXISTS cases_sender RENAME TO alerts_sender;
DROP INDEX IF EXISTS cases_queue;
DROP INDEX IF EXISTS cases_labelled;

-- Created by the optional AI layer, so they may not exist yet.
DO $$ BEGIN
    IF to_regclass('case_vectors') IS NOT NULL THEN
        ALTER TABLE case_vectors RENAME TO alert_vectors;
        ALTER TABLE alert_vectors RENAME COLUMN case_id TO alert_id;
    END IF;
    IF to_regclass('llm_traces') IS NOT NULL THEN
        ALTER TABLE llm_traces RENAME COLUMN case_id TO alert_id;
    END IF;
END $$;

CREATE TABLE parties (
    party_id    TEXT PRIMARY KEY,
    name        TEXT,
    kind        TEXT,
    -- An account the bank's customer file does not list gets a customer of its own.
    provisional BOOLEAN NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- The primary key is the rule: an account belongs to exactly one customer.
CREATE TABLE party_accounts (
    account   TEXT PRIMARY KEY,
    party_id  TEXT NOT NULL REFERENCES parties
);
CREATE INDEX party_accounts_party ON party_accounts (party_id);

CREATE TABLE cases (
    case_id           TEXT PRIMARY KEY,
    party_id          TEXT NOT NULL REFERENCES parties,
    status            TEXT NOT NULL DEFAULT 'new' CHECK (status IN (
                          'new', 'in_review', 'waiting_info', 'drafting', 'pending_control',
                          'pending_signature', 'ready_to_file', 'filed', 'closed')),
    version           INTEGER NOT NULL DEFAULT 1,
    -- alert, or sample for a customer drawn from below the threshold. Hidden from investigators.
    origin            TEXT NOT NULL DEFAULT 'alert' CHECK (origin IN ('alert', 'sample')),
    -- Whether the investigator sees the scores at once or only after their own assessment.
    score_display     TEXT NOT NULL DEFAULT 'after_assessment'
                          CHECK (score_display IN ('after_assessment', 'immediate')),
    risk_score        DOUBLE PRECISION NOT NULL,

    opened_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- The deadline the transfers alone impose; suspicion and signs of a crime can only shorten it.
    evidence_due_at   TIMESTAMPTZ NOT NULL,
    evidence_due_reason TEXT NOT NULL,
    due_at            TIMESTAMPTZ NOT NULL,
    due_reason        TEXT NOT NULL,
    suspected_at      TIMESTAMPTZ,
    crime_signs_at    TIMESTAMPTZ,
    snoozed_until     TIMESTAMPTZ,

    assignee_id       TEXT,
    assignee          TEXT,
    drafter_id        TEXT,
    drafter           TEXT,
    controller_id     TEXT,
    controller        TEXT,
    signer_id         TEXT,
    signer            TEXT,

    outcome           TEXT,
    outcome_reason    TEXT,
    report_summary    TEXT,
    return_reason     TEXT,
    confirmation_code TEXT,
    previous_case_id  TEXT REFERENCES cases,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    closed_at         TIMESTAMPTZ,

    -- The service checks these first; the database makes them impossible to get around.
    CHECK (controller_id <> drafter_id),
    CHECK (signer_id <> drafter_id),
    CHECK (signer_id IS NULL OR controller_id IS NOT NULL)
);

CREATE UNIQUE INDEX cases_one_open ON cases (party_id) WHERE status NOT IN ('filed', 'closed');
CREATE INDEX cases_queue ON cases (status, due_at, risk_score DESC)
    WHERE status NOT IN ('filed', 'closed');
CREATE INDEX cases_party ON cases (party_id, opened_at DESC);

-- Existing rows: every account becomes a provisional customer until the customer file is loaded.
INSERT INTO parties (party_id, provisional)
    SELECT DISTINCT 'account:' || regexp_replace(sender_node, '^0+(?=[0-9])', ''), TRUE FROM alerts;
INSERT INTO party_accounts (account, party_id)
    SELECT DISTINCT regexp_replace(sender_node, '^0+(?=[0-9])', ''),
           'account:' || regexp_replace(sender_node, '^0+(?=[0-9])', '') FROM alerts;

ALTER TABLE alerts
    ADD COLUMN case_id TEXT REFERENCES cases,
    ADD COLUMN due_at TIMESTAMPTZ;

-- A finished case keeps its verdict and stays on its own; open ones join their customer's case.
INSERT INTO cases (case_id, party_id, status, risk_score, opened_at, evidence_due_at,
                   evidence_due_reason, due_at, due_reason, assignee, outcome, outcome_reason,
                   updated_at, closed_at)
    SELECT 'case_' || substr(md5(alert_id), 1, 16),
           'account:' || regexp_replace(sender_node, '^0+(?=[0-9])', ''),
           'closed', risk_score, created_at, created_at + INTERVAL '3 days', 'transfer',
           created_at + INTERVAL '3 days', 'transfer', assignee, outcome, outcome_notes,
           updated_at, closed_at
      FROM alerts WHERE status = 'closed';
INSERT INTO cases (case_id, party_id, risk_score, opened_at, evidence_due_at, evidence_due_reason,
                   due_at, due_reason)
    SELECT 'case_' || substr(md5('open' || party), 1, 16), 'account:' || party, max(risk_score),
           min(created_at), min(created_at) + INTERVAL '3 days', 'transfer',
           min(created_at) + INTERVAL '3 days', 'transfer'
      FROM (SELECT *, regexp_replace(sender_node, '^0+(?=[0-9])', '') AS party FROM alerts) old
     WHERE status <> 'closed' GROUP BY party;
UPDATE alerts SET
    due_at = created_at + INTERVAL '3 days',
    case_id = CASE WHEN status = 'closed' THEN 'case_' || substr(md5(alert_id), 1, 16)
                   ELSE 'case_' || substr(md5('open' ||
                        regexp_replace(sender_node, '^0+(?=[0-9])', '')), 1, 16) END;

ALTER TABLE alerts
    ALTER COLUMN case_id SET NOT NULL,
    ALTER COLUMN due_at SET NOT NULL,
    DROP COLUMN status, DROP COLUMN assignee, DROP COLUMN outcome, DROP COLUMN outcome_notes,
    DROP COLUMN closed_at, DROP COLUMN updated_at;
CREATE INDEX alerts_case ON alerts (case_id, risk_score DESC);
CREATE INDEX alerts_receiver ON alerts (receiver_node);
