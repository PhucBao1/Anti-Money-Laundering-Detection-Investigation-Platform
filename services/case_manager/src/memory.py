"""
What the platform remembers — and why most of it is SQL, not a vector store.

THE QUESTION MEMORY ACTUALLY ANSWERS
------------------------------------
"Have we seen this before?" And when an analyst asks it, they mean one of three things, only one of
which is fuzzy:

  1. THIS ACCOUNT.        Exactly this account, in another case. That is an equality predicate on
                          an indexed column. A vector search would answer it worse and slower.

  2. THIS COUNTERPARTY.   The receiving BANK, across cases. "This institution is in four other open
                          cases this week" is a pattern no per-transaction model can see, and it is
                          a GROUP BY.

  3. SOMETHING LIKE THIS. A case that FEELS like this one — same shape, different accounts. That
                          one is genuinely semantic, and it is the only one that needs embeddings.

Reaching for a vector database to answer (1) and (2) is how a system ends up with an approximate
answer to a question that had an exact one. So this module does the exact things exactly, and keeps
the fuzzy thing for the fuzzy question.

AND THE MOST VALUABLE MEMORY IS THE ANALYST'S
---------------------------------------------
`outcome` — CONFIRMED or FALSE_POSITIVE — is the only new information this platform produces. A
receiver that an analyst has closed as a false positive twice is a receiver the next case should
say so about, loudly, before an analyst spends another hour on it. That is not a nice-to-have: at
the deployed threshold this model runs at 38.9% precision, which means three in five alerts are
somebody's wasted afternoon.
"""
from __future__ import annotations

import logging

from services.case_manager.src.store import connect

logger = logging.getLogger(__name__)


def related_cases(sender: str, receiver: str, limit: int = 5) -> list[dict]:
    """
    Cases involving either of these accounts, or their banks — with what the analyst concluded.

    UNTRUSTED TEXT IS NOT RETURNED. `outcome_notes` is free text typed by a human, it is the one
    injection surface this system has, and it comes back into the NEXT case's prompt. It is scanned
    and fenced by the caller (guardrails.scan_untrusted); it is not silently spliced in here, where
    a reader would not think to look for it.
    """
    sender_bank = sender.split("_", 1)[0]
    receiver_bank = receiver.split("_", 1)[0]

    sql = """
    SELECT case_id, sender_node, receiver_node, decision, risk_score,
           status, outcome, decided_at,
           CASE
             WHEN sender_node = %(sender)s OR receiver_node = %(receiver)s THEN 'same account'
             WHEN sender_node = %(receiver)s OR receiver_node = %(sender)s THEN 'reversed'
             ELSE 'same bank'
           END AS relation
    FROM cases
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
        # Memory is an enrichment. A case with no history is a case; a case that never opened is a
        # hole in a compliance record.
        logger.warning("memory lookup failed for %s -> %s", sender, receiver, exc_info=True)
        return []

    return [
        {
            "case_id": row[names.index("case_id")],
            "relation": row[names.index("relation")],
            "decision": row[names.index("decision")],
            "status": row[names.index("status")],
            # THE FACT THAT MATTERS. An analyst already looked at this and said what it was.
            "analyst_outcome": row[names.index("outcome")],
            "when": row[names.index("decided_at")].isoformat(),
        }
        for row in rows
    ]


def false_positive_history(receiver: str) -> dict:
    """
    Has an analyst already told us this receiver is fine?

    The model runs at 38.9% precision at its deployed threshold: three in five alerts are a wasted
    afternoon. An account an analyst has cleared twice should say so at the top of the case, not
    make a third analyst rediscover it.

    This is also the shape of the FEEDBACK LOOP — these outcomes are the labels the next model
    trains on. A platform that generates them and never reads them back is a platform doing the
    expensive half of the job.
    """
    sql = """
    SELECT outcome, count(*) AS n, max(closed_at) AS last_seen
    FROM cases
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
