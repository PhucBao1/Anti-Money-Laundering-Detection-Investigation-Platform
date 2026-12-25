"""The table between the API, which asks, and the worker, which answers."""
from __future__ import annotations

import json
import secrets

import psycopg2.errors
import psycopg2.extras

from case_manager import audit
from case_manager.auth import User
from case_manager.store import connect
from case_manager.workflow import NotFound, Refused

# A worker that died leaves its run behind. No honest run takes this long.
STALE = "10 minutes"
SHOWN_QUESTIONS = 30


def enqueue_in(cur, case_id: str, task: str, user: User, question: str | None = None) -> str:
    run_id = f"run_{secrets.token_hex(8)}"
    cur.execute("INSERT INTO assistant_runs (run_id, case_id, task, question, asked_by_id,"
                " asked_by) VALUES (%s, %s, %s, %s, %s, %s)",
                (run_id, case_id, task, question, user.id, user.username))
    return run_id


def enqueue(case_id: str, party_id: str, task: str, user: User, question: str | None = None,
            dsn: str = None) -> str:
    try:
        with connect(dsn) as conn, conn.cursor() as cur:
            run_id = enqueue_in(cur, case_id, task, user, question)
            audit.record(cur, user, f"assistant_{task}", case_id=case_id, party_id=party_id,
                         run_id=run_id, **({"question": question} if question else {}))
            return run_id
    except psycopg2.errors.UniqueViolation:
        raise Refused("the assistant is already working on this", code="assistant_busy") from None


def of_case(case_id: str, dsn: str = None) -> list[dict]:
    """The latest brief and report draft, and the questions, oldest first."""
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT run_id, task, question, status, failure, result, evidence, asked_by,
                   created_at, finished_at, model
              FROM (SELECT *, row_number() OVER (PARTITION BY task ORDER BY created_at DESC) AS n
                      FROM assistant_runs WHERE case_id = %s) recent
             WHERE n = 1 OR (task = 'question' AND n <= %s) ORDER BY created_at
            """, (case_id, SHOWN_QUESTIONS))
        return [dict(row) for row in cur.fetchall()]


def stop(case_id: str, party_id: str, run_id: str, user: User, dsn: str = None) -> None:
    """The request already sent cannot be called back, but its answer is thrown away."""
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("UPDATE assistant_runs SET status = 'stopped', finished_at = NOW()"
                    " WHERE run_id = %s AND case_id = %s AND status IN ('queued', 'running')",
                    (run_id, case_id))
        if cur.rowcount == 0:
            raise NotFound("nothing to stop", code="not_found")
        audit.record(cur, user, "assistant_stop", case_id=case_id, party_id=party_id,
                     run_id=run_id)


def claim(dsn: str = None) -> dict | None:
    """Give the caller the oldest waiting run."""
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("UPDATE assistant_runs SET status = 'failed', failure = 'unavailable',"
                    " finished_at = NOW() WHERE status = 'running'"
                    f" AND started_at < NOW() - INTERVAL '{STALE}'")
        cur.execute(
            """
            UPDATE assistant_runs SET status = 'running', started_at = NOW()
             WHERE run_id = (SELECT run_id FROM assistant_runs WHERE status = 'queued'
                              ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING *
            """)
        return cur.fetchone()


def is_stopped(run_id: str, dsn: str = None) -> bool:
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT status FROM assistant_runs WHERE run_id = %s", (run_id,))
        return cur.fetchone()[0] != "running"


def finish(run_id: str, *, result: dict | None = None, failure: str | None = None,
           rejections: list[str] = (), attempts: int = 0, model: str = None, prompt: str = None,
           evidence: str = None, dsn: str = None) -> bool:
    """Store the outcome. Return False when the run was stopped meanwhile."""
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE assistant_runs SET status = %s, result = %s, failure = %s, rejections = %s,"
            " attempts = %s, model = %s, prompt = %s, evidence = %s, finished_at = NOW()"
            " WHERE run_id = %s AND status = 'running'",
            ("done" if result is not None else "failed",
             None if result is None else json.dumps(result, ensure_ascii=False, default=str),
             failure, json.dumps(list(rejections), ensure_ascii=False), attempts, model, prompt,
             evidence, run_id))
        return cur.rowcount == 1
