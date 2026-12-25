"""A local journal of audit events that Kafka has not acknowledged yet.

An event is written here before it is produced and removed when the broker confirms it, so
neither a broker outage nor a killed process loses a decision. Delivery is at least once.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path


class AuditOutbox:
    """SQLite-backed, and safe to share between threads and uvicorn worker processes."""

    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, timeout=5, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS outbox ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " payload TEXT NOT NULL,"
            " attempted_at REAL NOT NULL)")

    def add(self, payload: dict) -> int:
        with self._lock:
            return self._db.execute(
                "INSERT INTO outbox (payload, attempted_at) VALUES (?, ?)",
                (json.dumps(payload), time.time())).lastrowid

    def acknowledge(self, row_id: int) -> None:
        with self._lock:
            self._db.execute("DELETE FROM outbox WHERE id = ?", (row_id,))

    def claim_unacknowledged(self, older_than: float, limit: int = 200) -> list[tuple[int, dict]]:
        """Take events whose last attempt is `older_than` seconds old.

        Claiming resets the attempt time in the same statement, so two workers never resend
        the same event together.
        """
        now = time.time()
        with self._lock:
            rows = self._db.execute(
                "UPDATE outbox SET attempted_at = ? WHERE id IN ("
                " SELECT id FROM outbox WHERE attempted_at <= ? ORDER BY id LIMIT ?)"
                " RETURNING id, payload",
                (now, now - older_than, limit)).fetchall()
        return [(row_id, json.loads(payload)) for row_id, payload in sorted(rows)]

    def pending(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            self._db.close()
