"""Exact lookups over past cases: same account, same bank, and earlier verdicts.

These are plain SQL because the questions are exact. Fuzzy similarity lives in semantic.py.
"""
from __future__ import annotations

import logging

from case_manager.store import connect

logger = logging.getLogger(__name__)


def related_cases(sender: str, receiver: str, limit: int = 5) -> list[dict]:
    """Return cases that share an account or bank with this transfer, closed cases first.

    `outcome_notes` is left out on purpose: it is free text and would enter the next prompt.
    To use it, pass it through `guardrails.scan_untrusted` and `guardrails.fence` first.
    """
    sender_bank = sender.split("_", 1)[0]
    receiver_bank = receiver.split("_", 1)[0]

    sql = """
    SELECT case_id, sender_node, receiver_node, decision,
           status, outcome, decided_at,
           CASE
             WHEN sender_node = %(sender)s OR receiver_node = %(receiver)s THEN 'same account'
             WHEN sender_node = %(receiver)s OR receiver_node = %(sender)s THEN 'reversed'
             ELSE 'same bank'
           END AS relation
    FROM alerts JOIN cases USING (case_id)
    WHERE (sender_node IN (%(sender)s, %(receiver)s)
           OR receiver_node IN (%(sender)s, %(receiver)s)
           OR split_part(sender_node, '_', 1) IN (%(sender_bank)s, %(receiver_bank)s)
           OR split_part(receiver_node, '_', 1) IN (%(sender_bank)s, %(receiver_bank)s))
    ORDER BY
      -- A CLOSED case first. An analyst's verdict is worth more than another open alert, and it is
      -- the only fact here that a human actually established.
      (outcome IS NOT NULL) DESC,
      decided_at DESC
    LIMIT %(limit)s
    """
    params = {"sender": sender, "receiver": receiver,
              "sender_bank": sender_bank, "receiver_bank": receiver_bank, "limit": limit}

    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
            names = [d[0] for d in cur.description]
    except Exception:
        # Optional enrichment: the case must still open.
        logger.warning("memory lookup failed for %s -> %s", sender, receiver, exc_info=True)
        return []

    return [
        {
            "case_id": row[names.index("case_id")],
            "relation": row[names.index("relation")],
            "decision": row[names.index("decision")],
            "status": row[names.index("status")],
            "analyst_outcome": row[names.index("outcome")],
            "when": row[names.index("decided_at")].isoformat(),
        }
        for row in rows
    ]


def false_positive_history(receiver: str) -> dict:
    """Return how often analysts closed cases for this receiver, grouped by outcome."""
    sql = """
    SELECT outcome, count(DISTINCT case_id) AS n, max(closed_at) AS last_seen
    FROM alerts JOIN cases USING (case_id)
    WHERE receiver_node = %(receiver)s AND outcome IS NOT NULL
    GROUP BY outcome
    """
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(sql, {"receiver": receiver})
            counts = {row[0]: {"n": row[1], "last_seen": row[2].isoformat() if row[2] else None}
                      for row in cur.fetchall()}
    except Exception:
        logger.warning("outcome history failed for %s", receiver, exc_info=True)
        return {}

    return counts
