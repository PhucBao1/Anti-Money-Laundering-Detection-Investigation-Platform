"""The people who have signed in, remembered so that cases can be assigned by username."""
from __future__ import annotations

import time

from case_manager.auth import User
from case_manager.store import connect

REFRESH_SECONDS = 300
_seen: dict[tuple, float] = {}


def investigators(dsn: str = None) -> list[str]:
    """Return who can be given a case."""
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT username FROM staff WHERE 'investigator' = ANY(roles)"
                    " ORDER BY username")
        return [row[0] for row in cur.fetchall()]


def remember(user: User, dsn: str = None) -> None:
    key = (user.id, user.username, user.roles)
    if time.monotonic() - _seen.get(key, float("-inf")) < REFRESH_SECONDS:
        return
    with connect(dsn) as conn, conn.cursor() as cur:
        # A username can move to a new account; the old one must not keep receiving work.
        cur.execute("DELETE FROM staff WHERE username = %s AND user_id <> %s",
                    (user.username, user.id))
        cur.execute(
            "INSERT INTO staff (user_id, username, roles) VALUES (%s, %s, %s)"
            " ON CONFLICT (user_id) DO UPDATE SET username = EXCLUDED.username,"
            " roles = EXCLUDED.roles, last_seen_at = NOW()",
            (user.id, user.username, sorted(role.value for role in user.roles)))
    _seen[key] = time.monotonic()
