"""What each role is shown: queues, the home page, and a case with or without its scores.

Two things are held back. An investigator sees the scores and the AI write-up only after
recording their own assessment. Nobody working a case is told it came from the random sample
until it is finished; the detection manager and the auditor are.
"""
from __future__ import annotations

import psycopg2.extras

from fincrime_core.contracts.case import FINISHED, Case, CaseStatus as S
from case_manager import audit, store
from case_manager.auth import Role, User
from case_manager.store import connect

_OPEN = "c.status NOT IN ('filed', 'closed')"

# Queue id -> condition. `%(user)s` is the caller's id.
QUEUES = {
    "unassigned": "c.status = 'new'",
    "mine": f"c.assignee_id = %(user)s AND {_OPEN}",
    "returned": "c.assignee_id = %(user)s AND c.status = 'drafting' AND c.return_reason IS NOT NULL",
    "waiting": "c.assignee_id = %(user)s AND c.status = 'waiting_info'",
    "control": "c.status = 'pending_control' AND c.drafter_id <> %(user)s",
    "signature": "c.status = 'pending_signature' AND c.drafter_id <> %(user)s",
    "filing": "c.status = 'ready_to_file'",
    "overdue": f"c.due_at < NOW() AND {_OPEN}",
    "open": _OPEN,
}

# The work each role should see first, most urgent section first.
HOME = {
    Role.INVESTIGATOR: ("returned", "mine", "waiting", "unassigned"),
    Role.CONTROLLER: ("control",),
    Role.LEGAL_REPRESENTATIVE: ("signature", "filing"),
    Role.DETECTION_MANAGER: ("overdue", "unassigned"),
    Role.AUDITOR: ("overdue",),
}

_LIST = """
SELECT c.case_id, c.party_id, p.name AS party_name, c.status, c.version, c.opened_at,
       c.due_at, c.due_reason, c.due_at < NOW() AND c.status NOT IN ('filed', 'closed') AS overdue,
       c.assignee, c.outcome, c.previous_case_id, c.snoozed_until,
       (SELECT count(*) FROM alerts a WHERE a.case_id = c.case_id) AS alerts,
       COALESCE((SELECT jsonb_agg(DISTINCT hit - 'weight')
                   FROM alerts a, jsonb_array_elements(a.rule_hits) hit
                  WHERE a.case_id = c.case_id), '[]') AS reasons,
       COALESCE((SELECT jsonb_object_agg(currency, total) FROM (
                     SELECT pay_currency AS currency, sum(amount_paid) AS total FROM alerts a
                      WHERE a.case_id = c.case_id AND pay_currency IS NOT NULL
                      GROUP BY pay_currency) sums), '{}') AS amounts
  FROM cases c JOIN parties p USING (party_id)
"""


def queue(name: str, user: User, limit: int = 50, dsn: str = None) -> list[dict]:
    """The legal deadline orders the queue; the score only breaks ties."""
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"{_LIST} WHERE {QUEUES[name]} ORDER BY c.due_at, c.risk_score DESC, c.case_id"
                    " LIMIT %(limit)s", {"user": user.id, "limit": limit})
        return [dict(row) for row in cur.fetchall()]


def home(user: User, dsn: str = None) -> dict:
    """The caller's work, not statistics about it."""
    names = list(dict.fromkeys(name for role in HOME if user.has(role) for name in HOME[role]))
    with connect(dsn) as conn, conn.cursor() as cur:
        counts = {}
        for name in names:
            cur.execute(f"SELECT count(*) FROM cases c WHERE {QUEUES[name]}", {"user": user.id})
            counts[name] = cur.fetchone()[0]
    page = {"user": user.username, "roles": sorted(role.value for role in user.roles),
            "sections": [{"queue": name, "count": counts[name],
                          "cases": queue(name, user, limit=5, dsn=dsn)} for name in names]}
    if user.has(Role.DETECTION_MANAGER):
        page["workload"] = workload(dsn)
    if user.has(Role.AUDITOR):
        page["refused_actions"] = audit.denials(limit=20, dsn=dsn)
    return page


def workload(dsn: str = None) -> list[dict]:
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"SELECT c.assignee, count(*) AS open,"
                    f" count(*) FILTER (WHERE c.due_at < NOW()) AS overdue FROM cases c"
                    f" WHERE {_OPEN} AND c.assignee IS NOT NULL GROUP BY c.assignee"
                    f" ORDER BY open DESC, c.assignee")
        return [dict(row) for row in cur.fetchall()]


def _finished(row: dict) -> bool:
    return S(row["status"]) in FINISHED


def may_see_scores(row: dict, user: User, dsn: str = None) -> bool:
    # Checked first: holding a second role must not open the scores early.
    if not user.has(Role.INVESTIGATOR):
        return True
    return (_finished(row) or row["score_display"] == "immediate"
            or has_assessed(row, user, dsn))


def has_assessed(row: dict, user: User, dsn: str = None) -> bool:
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM assessments WHERE case_id = %s AND user_id = %s",
                    (row["case_id"], user.id))
        return cur.fetchone() is not None


def may_see_origin(row: dict, user: User) -> bool:
    works_cases = user.has(Role.INVESTIGATOR, Role.CONTROLLER, Role.LEGAL_REPRESENTATIVE)
    return _finished(row) or not works_cases


def case_detail(row: dict, user: User, dsn: str = None) -> dict:
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"{_LIST} WHERE c.case_id = %(case)s", {"case": row["case_id"]})
        listed = dict(cur.fetchone())
        cur.execute("SELECT * FROM information_requests WHERE case_id = %s ORDER BY asked_at",
                    (row["case_id"],))
        requests = [dict(request) for request in cur.fetchall()]
    detail = {**listed, **Case(**row).model_dump(), "information_requests": requests,
              "scores_visible": may_see_scores(row, user, dsn),
              "assessed": has_assessed(row, user, dsn)}
    if may_see_origin(row, user):
        detail["origin"] = row["origin"]
    return detail


def evidence(case_id: str, dsn: str = None) -> list[dict]:
    """What happened, without the model's opinion of it."""
    return [alert.model_dump(include={
        "alert_id", "source", "transaction_id", "sender_node", "receiver_node", "event_time", "amount_paid",
        "pay_currency", "amount_received", "recv_currency", "payment_format", "rule_hits", "ring",
        "rules_version", "feature_snapshot", "missing_features"}) for alert in store.alerts_of(case_id, dsn)]


def scores(row: dict, user: User, dsn: str = None) -> list[dict]:
    fields = {"alert_id", "risk_score", "model_risk", "model_score", "rule_score",
              "top_features", "llm_triage"}
    # An approved transfer can only be here through the sample.
    if may_see_origin(row, user):
        fields.add("decision")
    return [alert.model_dump(include=fields) for alert in store.alerts_of(row["case_id"], dsn)]


def timeline(case_id: str, dsn: str = None) -> list[dict]:
    """Transfers and steps taken, oldest first. Who looked at the case is only in the audit log."""
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            """
            SELECT COALESCE(event_time, decided_at) AS at, 'transfer' AS what, NULL AS actor,
                   jsonb_build_object('alert_id', alert_id, 'from', sender_node,
                       'to', receiver_node, 'amount', amount_paid, 'currency', pay_currency) AS detail
              FROM alerts WHERE case_id = %(case)s
            UNION ALL
            SELECT at, action, actor, detail FROM audit_events
             WHERE case_id = %(case)s AND result = 'done' AND action NOT LIKE 'view%%'
            ORDER BY at
            """, {"case": case_id})
        return [dict(row) for row in cur.fetchall()]
