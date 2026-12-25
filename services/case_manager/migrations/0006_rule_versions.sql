ALTER TABLE alerts ADD COLUMN rules_version INTEGER;

CREATE TABLE rule_versions (
    version         SERIAL PRIMARY KEY,
    status          TEXT NOT NULL DEFAULT 'draft'
                    CHECK (status IN ('draft', 'simulated', 'pending', 'active', 'retired', 'discarded')),
    -- Bumped by every change, so a stale screen cannot overwrite a newer one.
    revision        INTEGER NOT NULL DEFAULT 1,
    based_on        INTEGER REFERENCES rule_versions,
    rules           JSONB NOT NULL,
    reason          TEXT,
    created_by      TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- Everyone who created, edited or submitted it. None of them may approve it.
    author_ids      TEXT[] NOT NULL,
    simulation      JSONB,
    -- The version in force when the simulation compared them.
    simulated_against INTEGER REFERENCES rule_versions,
    submitted_by    TEXT,
    submitted_at    TIMESTAMPTZ,
    return_reason   TEXT,
    approved_by_id  TEXT,
    approved_by     TEXT,
    activated_at    TIMESTAMPTZ,
    retired_at      TIMESTAMPTZ,
    CHECK (approved_by_id IS NULL OR approved_by_id <> ALL (author_ids)),
    CHECK (status NOT IN ('simulated', 'pending') OR simulation IS NOT NULL)
);
CREATE UNIQUE INDEX rule_versions_one_active ON rule_versions (status) WHERE status = 'active';

-- Decisions name the version they were made with, so what it said must never change.
CREATE FUNCTION rule_versions_are_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'rule versions are never deleted';
    END IF;
    IF OLD.rules IS DISTINCT FROM NEW.rules AND OLD.status NOT IN ('draft', 'simulated') THEN
        RAISE EXCEPTION 'rule version % can no longer be edited', OLD.version;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER rule_versions_final BEFORE UPDATE OR DELETE ON rule_versions
    FOR EACH ROW EXECUTE FUNCTION rule_versions_are_final();
