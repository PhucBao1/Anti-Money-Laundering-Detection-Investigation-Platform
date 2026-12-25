"""The suspicious transaction report: six parts, following Mẫu số 01 of Circular 58/2026.

The platform fills in what it knows, a person writes sections IV.3 and IV.4 and picks the clauses.
Submitting stores the whole report, so the two approvers sign exactly what they read. The form was
read through docs/product/BUSINESS_WORKFLOWS.md, not the gazette text.
"""
from __future__ import annotations

import json
import os
from collections import defaultdict
from datetime import timedelta

import psycopg2.extras
from pydantic import BaseModel, ConfigDict, Field, field_validator

from case_manager import lakehouse, parties, store
from case_manager.assistant.tasks import CRIMES
from case_manager.auth import User
from case_manager.parties import canonical
from case_manager.store import connect

# Law 14/2022/QH15: articles 27 and 28 list the signs, by number of clauses.
CLAUSES = [f"27.{n}" for n in range(1, 9)] + [f"28.{n}" for n in range(1, 15)] + ["own_sign"]
MAX_PARTNERS = 20
SUBMITTED = ("pending_control", "pending_signature", "ready_to_file", "filed")
STATEMENT_DAYS = 180
# Asked for by the form, and nowhere in the platform's data.
UNKNOWN_ABOUT_CUSTOMER = ("identity_document", "address", "occupation", "beneficial_owner")


class Content(BaseModel):
    """What a person writes."""

    model_config = ConfigDict(extra="forbid")

    clauses: list[str] = []
    description: str = Field("", max_length=20_000)
    grounds: str = Field("", max_length=20_000)
    crimes: list[str] = []
    # Whether every transaction was completed; None until somebody says.
    completed: bool | None = None

    @field_validator("clauses")
    @classmethod
    def _known_clause(cls, value: list[str]) -> list[str]:
        if set(value) - set(CLAUSES):
            raise ValueError("no such clause")
        return sorted(set(value), key=CLAUSES.index)

    @field_validator("crimes")
    @classmethod
    def _known_crime(cls, value: list[str]) -> list[str]:
        if set(value) - set(CRIMES):
            raise ValueError("no such crime")
        return sorted(set(value))

    def missing(self) -> list[str]:
        """The parts without which the report cannot be submitted."""
        return [name for name, absent in (
            ("clauses", not self.clauses), ("completed", self.completed is None),
            ("description", not self.description.strip()), ("grounds", not self.grounds.strip()),
        ) if absent]


def read(row: dict, dsn: str = None) -> dict:
    """The submitted report once there is one that nobody returned, otherwise the draft."""
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT * FROM case_reports WHERE case_id = %s", (row["case_id"],))
        saved = cur.fetchone()
    if saved and saved["submitted"] and row["status"] in SUBMITTED:
        # Signatures come after submission, so they are read from the case.
        return {**saved["submitted"], "signatures": _signatures(row)}
    content = Content(**saved["content"]) if saved else Content()
    return build(row, content, saved["revision"] if saved else 0, dsn)


def build(row: dict, content: Content, revision: int, dsn: str = None) -> dict:
    alerts = store.alerts_of(row["case_id"], dsn)
    party = parties.profile(row["party_id"], dsn)
    own = {canonical(account) for account in party["accounts"]}
    transfers = _transfers(alerts)
    flows = _flows(transfers, own)
    times = [t["at"] for t in transfers]
    statement = _statement(sorted({canonical(a.subject_node) for a in alerts}))
    missing_about_customer = list(UNKNOWN_ABOUT_CUSTOMER)
    if party["provisional"]:
        missing_about_customer.insert(0, "customer_file")
    return {
        "revision": revision, "content": content.model_dump(), "missing": content.missing(),
        "reporter": {"bank": os.getenv("REPORTING_BANK", "Ngân hàng mẫu (dữ liệu mô phỏng)")},
        "previous_case_id": row["previous_case_id"],
        "signatures": _signatures(row),
        "customer": {"party_id": party["party_id"], "name": party["name"], "kind": party["kind"],
                     "accounts": party["accounts"], "missing": missing_about_customer},
        "related": _related(flows, own, dsn),
        "transactions": {
            "count": len(transfers), "first": min(times) if times else None,
            "last": max(times) if times else None, "flows": flows, "totals": _totals(flows)},
        "detected_at": min(a.decided_at for a in alerts),
        "done": _done(row["case_id"], dsn),
        "attachments": {"statement": statement, "has_ring": any(a.ring for a in alerts)},
    }


def _signatures(row: dict) -> dict:
    return {role: row[role] for role in ("drafter", "controller", "signer")}


def _transfers(alerts) -> list[dict]:
    """Every transfer the alerts rest on, once each."""
    found = {}
    for alert in alerts:
        ring = alert.ring
        if ring and ring.get("transfers"):
            for i, transaction in enumerate(ring["transfers"]):
                found.setdefault(transaction, {
                    "from": ring["accounts"][i], "to": ring["accounts"][i + 1],
                    "at": ring["times"][i], "amount": ring["amounts"][i],
                    "currency": ring["currencies"][i]})
        found.setdefault(alert.transaction_id, {
            "from": alert.sender_node, "to": alert.receiver_node,
            "at": (alert.event_time or alert.decided_at).isoformat(),
            "amount": alert.amount_paid or 0.0, "currency": alert.pay_currency or ""})
    return list(found.values())


def _flows(transfers: list[dict], own: set[str]) -> list[dict]:
    """Money in, out and between others, by counterparty: the table section IV.2 asks for."""
    sums: dict[tuple, list] = defaultdict(lambda: [0, 0.0])
    for t in transfers:
        source, target = canonical(t["from"]), canonical(t["to"])
        if source in own and target in own:
            key = ("internal", t["to"])
        elif source in own:
            key = ("out", t["to"])
        elif target in own:
            key = ("in", t["from"])
        else:
            # A step of a ring that does not touch the customer.
            key = ("between_others", f"{t['from']} {t['to']}")
        entry = sums[(*key, t["currency"])]
        entry[0] += 1
        entry[1] += t["amount"]
    rows = [{"direction": direction, "accounts": accounts.split(" "), "currency": currency,
             "count": count, "amount": round(amount, 2)}
            for (direction, accounts, currency), (count, amount) in sums.items()]
    return sorted(rows, key=lambda r: (r["direction"] == "between_others", -r["amount"]))


def _totals(flows: list[dict]) -> list[dict]:
    """Added up from the table itself, so the two cannot disagree."""
    sums: dict[tuple, float] = defaultdict(float)
    for row in flows:
        if row["direction"] in ("in", "out"):
            sums[(row["direction"], row["currency"])] += row["amount"]
    return [{"direction": direction, "currency": currency, "amount": round(amount, 2)}
            for (direction, currency), amount in sorted(sums.items())]


def _related(flows: list[dict], own: set[str], dsn: str = None) -> list[dict]:
    accounts = list(dict.fromkeys(
        account for row in flows for account in row["accounts"] if canonical(account) not in own))
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT account, party_id, name FROM party_accounts JOIN parties"
                    " USING (party_id) WHERE account = ANY(%s)",
                    ([canonical(account) for account in accounts],))
        owners = {account: (party_id, name) for account, party_id, name in cur.fetchall()}
    return [{"account": account, "party_id": owners.get(canonical(account), (None, None))[0],
             "name": owners.get(canonical(account), (None, None))[1]}
            for account in accounts[:MAX_PARTNERS]]


def _statement(accounts: list[str]) -> dict:
    """The form wants six months of statements; say how much there is."""
    first = last = None
    for account in accounts[:3]:
        try:
            transfers = lakehouse.account_history(account, limit=1000)["transfers"]
        except lakehouse.Unavailable:
            return {"first": None, "last": None, "covers_six_months": False}
        times = [t["event_time"] for t in transfers]
        if times:
            first = min(filter(None, (first, min(times))))
            last = max(filter(None, (last, max(times))))
    return {"first": first, "last": last, "covers_six_months": bool(
        first and last - first >= timedelta(days=STATEMENT_DAYS))}


def _done(case_id: str, dsn: str = None) -> list[dict]:
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT at, action, actor FROM audit_events WHERE case_id = %s"
                    " AND result = 'done' AND action IN ('case_opened', 'claim', 'assess',"
                    " 'ask_branch', 'record_answer', 'conclude') ORDER BY event_id", (case_id,))
        return [dict(row) for row in cur.fetchall()]


def save(case_id: str, revision: int, content: Content, user: User, dsn: str = None) -> int:
    """Store the text. `revision` is the one on the caller's screen. Return the new one."""
    from case_manager.workflow import Refused, change_case
    from fincrime_core.contracts.case import CaseStatus

    with change_case(case_id, None, user, "save_report", dsn) as change:
        change.require_assignee()
        change.require_status(CaseStatus.DRAFTING)
        change.cur.execute("SELECT revision FROM case_reports WHERE case_id = %s", (case_id,))
        current = change.cur.fetchone()
        if (current["revision"] if current else 0) != revision:
            raise Refused("the report changed since you opened it", code="stale")
        change.cur.execute(
            "INSERT INTO case_reports (case_id, revision, content, updated_by)"
            " VALUES (%s, %s, %s, %s) ON CONFLICT (case_id) DO UPDATE SET"
            " revision = EXCLUDED.revision, content = EXCLUDED.content,"
            " updated_by = EXCLUDED.updated_by, updated_at = NOW()",
            (case_id, revision + 1, content.model_dump_json(), user.username))
        # The case itself did not change, so whoever has it open need not reload.
        change.keep_version = True
        change.detail["revision"] = revision + 1
    return revision + 1


def freeze(cur, row: dict, dsn: str = None) -> Content:
    """Store what is being submitted. Raises `Invalid` naming the empty parts."""
    from case_manager.workflow import Invalid

    cur.execute("SELECT revision, content FROM case_reports WHERE case_id = %s FOR UPDATE",
                (row["case_id"],))
    saved = cur.fetchone()
    content = Content(**saved["content"]) if saved else Content()
    if content.missing():
        raise Invalid("the report is not complete", code="report_incomplete",
                      words=content.missing())
    report = build(row, content, saved["revision"], dsn)
    cur.execute("UPDATE case_reports SET submitted = %s WHERE case_id = %s",
                (json.dumps(report, ensure_ascii=False, default=str), row["case_id"]))
    return content

