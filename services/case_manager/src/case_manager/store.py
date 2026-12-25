"""Alerts and cases in Postgres.

Postgres rather than Iceberg, because cases need fast point reads and safe single-row updates.
Adding an alert is idempotent: Kafka may deliver the same audit event twice.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
from contextlib import contextmanager
from pathlib import Path

import psycopg2
import psycopg2.extras

from case_manager import deadlines
from fincrime_core.contracts.alert import Alert
from fincrime_core.contracts.case import Case, CaseOutcome

logger = logging.getLogger(__name__)

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
# Serialises migrations when the API and the consumer start together.
_MIGRATION_LOCK = 7_240_001


@contextmanager
def connect(dsn: str = None):
    conn = psycopg2.connect(dsn or os.environ["CASES_DSN"])
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema(dsn: str = None) -> None:
    """Apply every migration that has not run yet, in file order."""
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_MIGRATION_LOCK,))
        cur.execute("CREATE TABLE IF NOT EXISTS schema_migrations ("
                    " name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())")
        cur.execute("SELECT name FROM schema_migrations")
        applied = {row[0] for row in cur.fetchall()}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name in applied:
                continue
            cur.execute(path.read_text())
            cur.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
            logger.info("applied migration %s", path.name)
    logger.info("cases schema ready")


def add_alert(alert: Alert, origin: str = "alert", dsn: str = None) -> str | None:
    """Store the alert and put it in its customer's open case, opening one if there is none.

    Return the case id, or None when the alert is already stored: a redelivered event changes
    nothing. Runs in one transaction.
    """
    with connect(dsn) as conn, conn.cursor() as cur:
        return add_alert_in(cur, alert, origin)


def add_alert_in(cur, alert: Alert, origin: str = "alert") -> str | None:
    # Late imports: both modules need `connect` from this one.
    from case_manager import audit, parties

    cur.execute("SELECT 1 FROM alerts WHERE source = %s AND transaction_id = %s",
                (alert.source, alert.transaction_id))
    if cur.fetchone():
        return None

    party_id = parties.resolve(cur, alert.subject_node)
    # One alert at a time per customer, or two could each open a case.
    cur.execute("SELECT 1 FROM parties WHERE party_id = %s FOR UPDATE", (party_id,))
    due_at, due_reason = deadlines.from_evidence(alert.event_time or alert.decided_at,
                                                 alert.decided_at)
    cur.execute("SELECT * FROM cases WHERE party_id = %s ORDER BY opened_at DESC LIMIT 1"
                " FOR UPDATE", (party_id,))
    row = _one(cur)
    latest = Case(**row) if row else None

    if latest and not latest.finished:
        case_id = latest.case_id
        evidence_due, evidence_reason = min(
            (row["evidence_due_at"], row["evidence_due_reason"]), (due_at, due_reason))
        case_due, case_reason = deadlines.of_case(
            evidence_due, evidence_reason, latest.suspected_at, latest.crime_signs_at)
        cur.execute(
            """
            UPDATE cases SET risk_score = GREATEST(risk_score, %s), evidence_due_at = %s,
                   evidence_due_reason = %s, due_at = %s, due_reason = %s,
                   version = version + 1, updated_at = NOW()
             WHERE case_id = %s
            """, (alert.risk_score, evidence_due, evidence_reason, case_due, case_reason, case_id))
        action = "alert_added"
    else:
        case_id = f"case_{secrets.token_hex(8)}"
        cur.execute(
            """
            INSERT INTO cases (case_id, party_id, origin, score_display, risk_score,
                               evidence_due_at, evidence_due_reason, due_at, due_reason,
                               previous_case_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (case_id, party_id, origin, score_display_for(case_id), alert.risk_score,
                  due_at, due_reason, due_at, due_reason, latest.case_id if latest else None))
        action = "case_opened"

    cur.execute(
        """
        INSERT INTO alerts (
            alert_id, case_id, due_at, transaction_id, sender_node, receiver_node, decision,
            risk_score, model_risk, model_score, rule_score,
            event_time, amount_paid, pay_currency, amount_received, recv_currency,
            payment_format, missing_features,
            rule_hits, top_features, feature_snapshot, ring, llm_triage, decided_at, source,
            rules_version)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (alert.alert_id, case_id, due_at, alert.transaction_id, alert.sender_node,
         alert.receiver_node, alert.decision, alert.risk_score, alert.model_risk,
         alert.model_score, alert.rule_score, alert.event_time, alert.amount_paid,
         alert.pay_currency, alert.amount_received, alert.recv_currency, alert.payment_format,
         json.dumps(alert.missing_features),
         json.dumps([h.model_dump() for h in alert.rule_hits]),
         json.dumps([f.model_dump() for f in alert.top_features]),
         json.dumps(alert.feature_snapshot),
         json.dumps(alert.ring) if alert.ring is not None else None,
         json.dumps(alert.llm_triage) if alert.llm_triage is not None else None,
         alert.decided_at, alert.source, alert.rules_version))
    audit.record(cur, audit.SYSTEM, action, case_id=case_id, party_id=party_id,
                 alert_id=alert.alert_id)
    return case_id


def score_display_for(case_id: str) -> str:
    """Pick the case's arm of the score-timing comparison. The share defaults to none."""
    share = float(os.getenv("IMMEDIATE_SCORE_SHARE", "0"))
    draw = int(hashlib.sha256(case_id.encode()).hexdigest()[:8], 16) / 2**32
    return "immediate" if draw < share else "after_assessment"


def _one(cur) -> dict | None:
    """Fetch one row as a dict from a plain cursor."""
    row = cur.fetchone()
    return dict(zip((column.name for column in cur.description), row)) if row else None


def ping(dsn: str = None) -> None:
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM cases LIMIT 1")


def get(case_id: str, dsn: str = None) -> Case | None:
    row = get_row(case_id, dsn)
    return Case(**row) if row else None


def get_row(case_id: str, dsn: str = None) -> dict | None:
    """The whole row, including the origin and risk score that `Case` leaves out."""
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT * FROM cases WHERE case_id = %s", (case_id,))
        return cur.fetchone()


def alerts_of(case_id: str, dsn: str = None) -> list[Alert]:
    """Highest risk first."""
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT * FROM alerts WHERE case_id = %s ORDER BY risk_score DESC, alert_id",
                    (case_id,))
        return [Alert(**row) for row in cur.fetchall()]


def labelled(dsn: str = None) -> list[tuple[Alert, CaseOutcome]]:
    """Return the alerts of cases closed as CONFIRMED or FALSE_POSITIVE, usable as labels.

    INCONCLUSIVE and ESCALATED are excluded because neither is a verdict.
    """
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            "SELECT alerts.*, outcome FROM alerts JOIN cases USING (case_id)"
            " WHERE outcome IN (%s, %s) ORDER BY closed_at",
            (CaseOutcome.CONFIRMED.value, CaseOutcome.FALSE_POSITIVE.value))
        return [(Alert(**row), CaseOutcome(row["outcome"])) for row in cur.fetchall()]
