"""The append-only log of who saw, changed or was refused what.

Written in the same transaction as the change it describes, so neither exists without the other.
The database rejects updates and deletes on the table.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import psycopg2.extras

from case_manager.store import connect


@dataclass(frozen=True)
class Actor:
    id: str
    username: str


SYSTEM = Actor("system", "system")


def record(cur, actor, action: str, *, case_id: str = None, party_id: str = None,
           result: str = "done", **detail) -> None:
    cur.execute(
        "INSERT INTO audit_events (actor_id, actor, action, result, case_id, party_id, detail)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (actor.id, actor.username, action, result, case_id, party_id,
         json.dumps(detail, default=str)))


def record_now(actor, action: str, dsn: str = None, **fields) -> None:
    """Record on its own, for a read or for a refusal whose transaction was rolled back."""
    with connect(dsn) as conn, conn.cursor() as cur:
        record(cur, actor, action, **fields)


def of_case(case_id: str, limit: int = 500, dsn: str = None) -> list[dict]:
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT event_id, at, actor, action, result, detail FROM audit_events"
                    " WHERE case_id = %s ORDER BY event_id DESC LIMIT %s", (case_id, limit))
        return [dict(row) for row in cur.fetchall()]


def denials(limit: int = 50, dsn: str = None) -> list[dict]:
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT event_id, at, actor, action, case_id, detail FROM audit_events"
                    " WHERE result = 'denied' ORDER BY event_id DESC LIMIT %s", (limit,))
        return [dict(row) for row in cur.fetchall()]
