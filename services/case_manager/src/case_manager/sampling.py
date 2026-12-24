"""Draw a few customers a day from below the alert threshold, to estimate what is missed.

A customer with approved transfers and no alert that day gets a random number fixed by a secret,
the day and their id. The smallest numbers are selected, so the draw can be repeated and audited
but not predicted. The next number after the last selected one is every selected customer's
probability of selection, which turns the results into an unbiased estimate (bottom-k sampling)
without counting all customers. Investigators are not told which cases came from here.

Only draws below CANDIDATE_RATE are stored. Other approvals cost one lookup per account, once.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from datetime import date, datetime, timedelta, timezone

from fincrime_core.contracts.alert import Alert
from case_manager import parties, store
from case_manager.deadlines import VIETNAM

logger = logging.getLogger(__name__)

SEED = os.getenv("SAMPLE_SEED", "")
PER_DAY = int(os.getenv("SAMPLE_PER_DAY", "5"))
CANDIDATE_RATE = float(os.getenv("SAMPLE_CANDIDATE_RATE", "0.02"))

# Serialises runs when two consumers are up.
_RUN_LOCK = 7_240_002


def draw(day: date, party_id: str, seed: str) -> float:
    """A number in [0, 1), uniform over customers and independent from day to day."""
    digest = hmac.new(seed.encode(), f"{day.isoformat()}|{party_id}".encode(), hashlib.sha256)
    return int.from_bytes(digest.digest()[:7], "big") / 2**56


def consider(alert: Alert, dsn: str = None) -> bool:
    """Keep an approved transfer's sender as a candidate if their number is low enough."""
    if not SEED:
        return False
    day = alert.decided_at.astimezone(VIETNAM).date()
    if draw(day, _owner(alert.subject_node, dsn), SEED) >= CANDIDATE_RATE:
        return False
    with store.connect(dsn) as conn, conn.cursor() as cur:
        # The remembered owner is out of date once the customer file is loaded, so draw again.
        party_id = parties.resolve(cur, alert.subject_node)
        _owners[parties.canonical(alert.subject_node)] = party_id
        number = draw(day, party_id, SEED)
        if number >= CANDIDATE_RATE:
            return False
        cur.execute(
            "INSERT INTO sample_candidates (day, party_id, draw, event) VALUES (%s, %s, %s, %s)"
            " ON CONFLICT DO NOTHING", (day, party_id, number, alert.model_dump_json()))
        return cur.rowcount == 1


_owners: dict[str, str] = {}


def _owner(account: str, dsn: str = None) -> str:
    """The customer of an account, remembered so that most approvals need no query."""
    account = parties.canonical(account)
    if account not in _owners:
        if len(_owners) >= 500_000:
            _owners.clear()
        _owners[account] = parties.owner_of(account, dsn) or parties.PROVISIONAL_PREFIX + account
    return _owners[account]


def run(day: date, per_day: int = None, dsn: str = None) -> list[str]:
    """Open the day's sample cases. A day is drawn once; running it again does nothing."""
    per_day = PER_DAY if per_day is None else per_day
    with store.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_RUN_LOCK,))
        cur.execute("SELECT 1 FROM sample_runs WHERE day = %s", (day,))
        if cur.fetchone():
            return []
        cur.execute(
            """
            SELECT party_id, draw, event FROM sample_candidates candidate
             WHERE day = %s AND NOT EXISTS (
                   SELECT 1 FROM alerts JOIN cases USING (case_id)
                    WHERE cases.party_id = candidate.party_id
                      AND (alerts.decided_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date = %s)
             ORDER BY draw
            """, (day, day))
        candidates = cur.fetchall()
        selected = candidates[:per_day]
        probability = candidates[per_day][1] if len(candidates) > per_day else CANDIDATE_RATE
        cur.execute("INSERT INTO sample_runs (day, requested, candidates, probability)"
                    " VALUES (%s, %s, %s, %s)", (day, per_day, len(candidates), probability))
        opened = []
        for party_id, _, event in selected:
            alert = Alert(**(event if isinstance(event, dict) else json.loads(event)))
            case_id = store.add_alert_in(cur, alert, origin="sample")
            if case_id is None:
                continue
            cur.execute("INSERT INTO sample_selections (day, party_id, alert_id, case_id)"
                        " VALUES (%s, %s, %s, %s)", (day, party_id, alert.alert_id, case_id))
            opened.append(case_id)
    logger.info("sample for %s: %d of %d candidates, probability %.6f",
                day, len(opened), len(candidates), probability)
    return opened


def run_due(now: datetime = None, dsn: str = None) -> None:
    """Draw every finished day that has candidates and has not been drawn."""
    if not SEED:
        return
    today = (now or datetime.now(timezone.utc)).astimezone(VIETNAM).date()
    with store.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT DISTINCT day FROM sample_candidates WHERE day < %s AND day >= %s"
                    " AND day NOT IN (SELECT day FROM sample_runs) ORDER BY day",
                    (today, today - timedelta(days=7)))
        days = [row[0] for row in cur.fetchall()]
    for day in days:
        run(day, dsn=dsn)
