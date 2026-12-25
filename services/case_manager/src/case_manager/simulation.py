"""Replay past transfers under two rule sets, to see what a change would do before it is made.

Counts only what the rules flag by themselves. The model scores separately and is not replayed.
The history is built by `make rule-history` and knows which transfers turned out to be laundering.
"""
from __future__ import annotations

import os
import threading

import duckdb

from fincrime_core.rules import FIELDS, RuleSet

# One at a time: a replay reads every transfer.
_running = threading.Lock()


class Unavailable(RuntimeError):
    """There is no history to replay."""


def _path() -> str:
    return os.getenv("RULE_HISTORY_PATH", "data/rule_history/history.parquet")


def compare(current: RuleSet, proposed: RuleSet) -> dict:
    path = _path()
    if not os.path.exists(path):
        raise Unavailable(f"no history at {path}; run `make rule-history`")
    with _running, duckdb.connect() as db:
        db.execute("SET memory_limit = '1GB'; SET threads = 4")
        source = f"""
            SELECT *, {_score(current, 'a')} AS score_a, {_score(proposed, 'b')} AS score_b
              FROM (SELECT *, {_hits(current, 'a')}, {_hits(proposed, 'b')}
                      FROM read_parquet(?))"""
        counts = ", ".join(f"count(*) FILTER ({side}_{i})"
                           for side, rules in (("a", current), ("b", proposed))
                           for i in range(len(rules.rules)))
        limits = f"score_a >= {current.alert_at!r} AS a, score_b >= {proposed.alert_at!r} AS b"
        by_day = db.execute(f"""
            SELECT day, count(*), count(*) FILTER (a), count(*) FILTER (b),
                   count(*) FILTER (a AND laundering), count(*) FILTER (b AND laundering), {counts}
              FROM (SELECT *, {limits} FROM ({source})) GROUP BY day ORDER BY day""",
            [path]).fetchall()
        senders = db.execute(f"""
            SELECT count(DISTINCT sender) FILTER (a), count(DISTINCT sender) FILTER (b)
              FROM (SELECT *, {limits} FROM ({source}))""", [path]).fetchone()
        chains = db.execute(f"""
            SELECT typology, count(*), count(*) FILTER (a), count(*) FILTER (b),
                   count(*) FILTER (a AND NOT b), count(*) FILTER (b AND NOT a)
              FROM (SELECT chain, any_value(typology) AS typology, bool_or(a) AS a, bool_or(b) AS b
                      FROM (SELECT *, {limits} FROM ({source} WHERE chain IS NOT NULL))
                     GROUP BY chain)
             GROUP BY typology ORDER BY typology""", [path]).fetchall()

    totals = [sum(row[i] for row in by_day) for i in range(1, len(by_day[0]))]
    fired = totals[5:]
    half = len(current.rules)
    return {
        "transfers": totals[0], "days": len(by_day),
        "alerts": _pair(totals[1], totals[2]), "senders": _pair(*senders),
        "laundering": _pair(totals[3], totals[4]),
        "by_day": [{"day": row[0].isoformat(), **_pair(row[2], row[3])} for row in by_day],
        "by_rule": [{"rule_id": rule.rule_id, **_pair(fired[i], fired[half + i])}
                    for i, rule in enumerate(current.rules)],
        "chains": {"total": sum(r[1] for r in chains),
                   **_pair(sum(r[2] for r in chains), sum(r[3] for r in chains)),
                   "lost": sum(r[4] for r in chains), "gained": sum(r[5] for r in chains)},
        "by_typology": [{"typology": r[0], "total": r[1], **_pair(r[2], r[3]),
                         "lost": r[4], "gained": r[5]} for r in chains],
    }


def _pair(current: int, proposed: int) -> dict:
    return {"current": current, "proposed": proposed}


def _hits(rules: RuleSet, side: str) -> str:
    """One boolean column per rule. Names come from FIELDS and values are floats, never text."""
    position = {rule.rule_id: i for i, rule in enumerate(rules.rules)}
    columns = []
    for i, rule in enumerate(rules.rules):
        tests = [str(rule.enabled).lower()]
        for condition in rule.conditions:
            assert condition.field in FIELDS
            compare = "=" if condition.compare == "==" else condition.compare
            tests.append(f"{condition.field} {compare} {float(condition.value)!r}::DOUBLE")
        if rule.unless:
            tests.append(f"NOT {side}_{position[rule.unless]}")
        columns.append(f"({' AND '.join(tests)}) AS {side}_{i}")
    return ", ".join(columns)


def _score(rules: RuleSet, side: str) -> str:
    # Added in rule order as doubles, like RuleSet.evaluate: 0.3 + 0.3 + 0.2 must meet 0.8 in both.
    return "least(" + " + ".join(
        ["0::DOUBLE", *(f"CASE WHEN {side}_{i} THEN {rule.weight!r}::DOUBLE ELSE 0 END"
                        for i, rule in enumerate(rules.rules))]) + ", 1)"
