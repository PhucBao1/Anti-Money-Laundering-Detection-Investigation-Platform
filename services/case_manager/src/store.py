"""
Where cases live.

WHY POSTGRES AND NOT ICEBERG
---------------------------
The lakehouse is right for the audit trail: `gold.fraud_audit` is append-only, enormous,
and read in bulk by analytics. Iceberg is built for exactly that.

A case is the opposite workload on every axis:

    read      one case, by id, in milliseconds, because an analyst clicked it
    write     a small update, when that analyst reaches a conclusion
    volume    thousands, not tens of millions — only REVIEW and BLOCK open one
    integrity two analysts must not close the same case with different outcomes

Iceberg answers a point lookup by scanning manifests and rewriting whole data files for a
one-row update. It is the wrong tool, and forcing it would produce a case queue that is
slow to read and unsafe to write.

So: Postgres for the operational record. If the cases are ever wanted alongside the
lakehouse for analytics, they get exported there — that direction is easy, and the
reverse is not.

IDEMPOTENCY
-----------
Kafka is at-least-once, so the same audit event WILL arrive twice. `case_id` is derived
from the transaction, and the insert is an UPSERT that leaves an existing case alone. A
redelivery must never reopen a case an analyst has already closed.
"""
from __future__ import annotations

import json
import logging
import os
from contextlib import contextmanager
from datetime import datetime, timezone

import psycopg2
import psycopg2.extras

from libs.schemas.pydantic_models.case import Case, CaseOutcome, CaseStatus

logger = logging.getLogger(__name__)

DSN = os.getenv(
    "CASES_DSN",
    "postgresql://admin:password@localhost:5432/fraud_cases")

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    case_id           TEXT PRIMARY KEY,
    transaction_id    TEXT NOT NULL UNIQUE,

    sender_node       TEXT NOT NULL,
    receiver_node     TEXT NOT NULL,
    decision          TEXT NOT NULL,
    risk_score        DOUBLE PRECISION NOT NULL,
    model_score       DOUBLE PRECISION NOT NULL,
    rule_score        DOUBLE PRECISION NOT NULL,

    -- jsonb, not columns: the feature set changes with every retrain (15 -> 27 already
    -- happened), and a schema migration per model version is not a price worth paying
    -- for a record nothing joins on.
    rule_hits         JSONB NOT NULL DEFAULT '[]',
    top_features      JSONB NOT NULL DEFAULT '[]',
    feature_snapshot  JSONB NOT NULL DEFAULT '{}',

    -- Both attached by the consumer AFTER the decision (graph enrichment, then the agent's
    -- write-up) — nullable because neither is load-bearing. A case is complete with just the
    -- score, the rules, and this row; ring and llm_triage are what an analyst gets IN ADDITION.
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

-- The analyst queue: open cases, worst first. This is the one query that runs constantly.
CREATE INDEX IF NOT EXISTS cases_queue
    ON cases (status, risk_score DESC) WHERE status <> 'closed';

-- The training label lookup: "every case an analyst has closed with a verdict".
CREATE INDEX IF NOT EXISTS cases_labelled
    ON cases (outcome, closed_at) WHERE outcome IS NOT NULL;

CREATE INDEX IF NOT EXISTS cases_sender ON cases (sender_node);
"""


@contextmanager
def connect(dsn: str = None):
    conn = psycopg2.connect(dsn or DSN)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema(dsn: str = None) -> None:
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(SCHEMA)
    logger.info("cases schema ready")


def upsert(case: Case, dsn: str = None) -> bool:
    """
    Insert a case, or leave the existing one untouched. Returns True if it was created.

    ON CONFLICT DO NOTHING, deliberately. The alternative — updating on conflict — would
    let a Kafka redelivery overwrite an analyst's conclusion with the platform's original
    decision, silently discarding the only new information the system ever produces.
    """
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO cases (
                case_id, transaction_id, sender_node, receiver_node, decision,
                risk_score, model_score, rule_score,
                rule_hits, top_features, feature_snapshot, ring, llm_triage,
                decided_at, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (case_id) DO NOTHING
            """,
            (case.case_id, case.transaction_id, case.sender_node, case.receiver_node,
             case.decision, case.risk_score, case.model_score, case.rule_score,
             json.dumps([h.model_dump() for h in case.rule_hits]),
             json.dumps([f.model_dump() for f in case.top_features]),
             json.dumps(case.feature_snapshot),
             json.dumps(case.ring) if case.ring is not None else None,
             json.dumps(case.llm_triage) if case.llm_triage is not None else None,
             case.decided_at, case.status.value))
        return cur.rowcount == 1


def get(case_id: str, dsn: str = None) -> Case | None:
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT * FROM cases WHERE case_id = %s", (case_id,))
        row = cur.fetchone()
    return Case(**row) if row else None


def queue(limit: int = 50, status: CaseStatus = CaseStatus.OPEN, dsn: str = None) -> list[Case]:
    """The analyst queue: riskiest first. What an LLM triage assistant would read."""
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            "SELECT * FROM cases WHERE status = %s ORDER BY risk_score DESC LIMIT %s",
            (status.value, limit))
        return [Case(**row) for row in cur.fetchall()]


def close(case_id: str, outcome: CaseOutcome, analyst: str,
          notes: str = None, dsn: str = None) -> Case | None:
    """
    An analyst reaches a verdict. This is the moment a new fact enters the system.

    Refuses to re-close a closed case: a compliance record that can be rewritten after the
    fact is not a compliance record, and a label that can change under the model's feet is
    not a label.
    """
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            UPDATE cases
               SET status = 'closed', outcome = %s, assignee = %s, outcome_notes = %s,
                   closed_at = %s, updated_at = %s
             WHERE case_id = %s AND status <> 'closed'
            RETURNING *
            """,
            (outcome.value, analyst, notes,
             datetime.now(timezone.utc), datetime.now(timezone.utc), case_id))
        row = cur.fetchone()
    return Case(**row) if row else None


def labelled(dsn: str = None) -> list[Case]:
    """
    Every case an analyst has closed with a verdict — the labels the next model trains on.

    INCONCLUSIVE is excluded: it means nobody learned anything, and training on it as if it
    were clean would be inventing a label. ESCALATED is excluded for the opposite reason —
    it is not yet a verdict.
    """
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            "SELECT * FROM cases WHERE outcome IN (%s, %s) ORDER BY closed_at",
            (CaseOutcome.CONFIRMED.value, CaseOutcome.FALSE_POSITIVE.value))
        return [Case(**row) for row in cur.fetchall()]