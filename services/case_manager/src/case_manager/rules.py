"""The life of a rule set: draft, simulated, waiting for approval, in force, retired.

A version that has been submitted never changes again, and nobody who worked on it may approve it.
Approval publishes it to Redis, where the scoring service looks for it.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from contextlib import contextmanager

import psycopg2.extras
import redis

from case_manager import audit, simulation
from case_manager.auth import Role, User
from case_manager.store import connect
from case_manager.workflow import Forbidden, Invalid, NotFound, Refused, _required
from fincrime_core.rules import ACTIVE_KEY, BUILT_IN, Edits, PublishedRules, RuleSet

logger = logging.getLogger(__name__)

EDITABLE = ("draft", "simulated")
PUBLISH_SECONDS = 15


def ensure_first(dsn: str = None) -> None:
    """Record the built-in rules as version 1, so there is always one in force."""
    with connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("LOCK TABLE rule_versions IN EXCLUSIVE MODE")
        cur.execute("SELECT 1 FROM rule_versions LIMIT 1")
        if cur.fetchone() is None:
            cur.execute(
                "INSERT INTO rule_versions (status, rules, reason, created_by, author_ids,"
                " activated_at) VALUES ('active', %s, 'built in', 'system', '{system}', NOW())",
                (BUILT_IN.model_dump_json(),))


# ---- reading ----------------------------------------------------------------------------------

def versions(dsn: str = None) -> list[dict]:
    """Every version, newest first, without their rules."""
    return [{k: v for k, v in row.items() if k not in ("rules", "simulation")}
            for row in _select("ORDER BY version DESC", dsn=dsn)]


def get(version: int, user: User, dsn: str = None) -> dict:
    """One version with its rules, those it is compared with, and its simulation."""
    row = _one(version, dsn)
    base = row["based_on"] or row["version"]
    return {**row, "base_rules": _one(base, dsn)["rules"],
            "active_version": active(dsn).version,
            "worked_on": user.id in row["author_ids"]}


def active(dsn: str = None) -> PublishedRules:
    row, = _select("WHERE status = 'active'", dsn=dsn)
    return PublishedRules(version=row["version"], rules=row["rules"])


def _one(version: int, dsn: str = None) -> dict:
    rows = _select("WHERE version = %s", version, dsn=dsn)
    if not rows:
        raise NotFound(f"no rules version {version}", code="not_found")
    return rows[0]


def _select(clause: str, *parameters, dsn: str = None) -> list[dict]:
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"SELECT * FROM rule_versions {clause}", parameters)
        return [dict(row) for row in cur.fetchall()]


# ---- changing ---------------------------------------------------------------------------------

def draft(based_on: int, user: User, dsn: str = None) -> dict:
    """Start a new version from an existing one. An old version is brought back the same way."""
    source = _one(based_on, dsn)
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            "INSERT INTO rule_versions (based_on, rules, created_by, author_ids)"
            " VALUES (%s, %s, %s, %s) RETURNING *",
            (based_on, json.dumps(source["rules"]), user.username, [user.id]))
        row = dict(cur.fetchone())
        audit.record(cur, user, "rules_draft", version=row["version"], based_on=based_on)
    return row


def edit(version: int, revision: int, edits: Edits, user: User, dsn: str = None) -> dict:
    """Set the numbers, relative to the version it is based on. Any earlier simulation is void."""
    base = RuleSet.model_validate(_one(_one(version, dsn)["based_on"] or version, dsn)["rules"])
    try:
        rules = base.edited(edits)
    except ValueError as exc:
        raise Invalid(str(exc), code="bad_rules") from exc
    with _change(version, revision, user, "rules_edit", dsn) as change:
        change.require(*EDITABLE)
        change.author()
        change.set(rules=rules.model_dump_json(), status="draft", simulation=None,
                   simulated_against=None)
    return change.row


def simulate(version: int, revision: int, user: User, dsn: str = None) -> dict:
    """Replay history under this version and the one in force."""
    row = _one(version, dsn)
    if row["status"] not in EDITABLE:
        raise Refused("only a draft can be simulated", code="wrong_step")
    in_force = active(dsn)
    # Outside the transaction: it takes seconds, and the revision check below catches an edit.
    result = simulation.compare(in_force.rules, RuleSet.model_validate(row["rules"]))
    with _change(version, revision, user, "rules_simulate", dsn) as change:
        change.require(*EDITABLE)
        change.set(status="simulated", simulation=json.dumps(result),
                   simulated_against=in_force.version)
    return change.row


def submit(version: int, revision: int, reason: str, user: User, dsn: str = None) -> dict:
    with _change(version, revision, user, "rules_submit", dsn) as change:
        change.require("simulated")
        change.require_current_simulation()
        if change.row["rules"] == _one(change.row["based_on"], dsn)["rules"] \
                and change.row["based_on"] == active(dsn).version:
            raise Refused("nothing differs from the rules in force", code="no_change")
        change.author()
        change.set(status="pending", reason=_required(reason, "a reason"), return_reason=None,
                   submitted_by=user.username, submitted_at=_NOW)
    return change.row


def approve(version: int, revision: int, user: User, dsn: str = None) -> dict:
    with _change(version, revision, user, "rules_approve", dsn) as change:
        change.require("pending")
        if user.id in change.row["author_ids"]:
            raise Forbidden("whoever worked on a version cannot approve it", code="own_rules")
        change.require_current_simulation()
        change.cur.execute("UPDATE rule_versions SET status = 'retired', retired_at = NOW(),"
                           " revision = revision + 1 WHERE status = 'active'")
        change.set(status="active", approved_by_id=user.id, approved_by=user.username,
                   activated_at=_NOW)
    publish(dsn)
    return change.row


def send_back(version: int, revision: int, reason: str, user: User, dsn: str = None) -> dict:
    with _change(version, revision, user, "rules_return", dsn) as change:
        change.require("pending")
        change.detail["reason"] = _required(reason, "a reason")
        change.set(status="draft", return_reason=change.detail["reason"], simulation=None,
                   simulated_against=None)
    return change.row


def discard(version: int, revision: int, user: User, dsn: str = None) -> dict:
    with _change(version, revision, user, "rules_discard", dsn) as change:
        change.require(*EDITABLE)
        change.set(status="discarded")
    return change.row


_NOW = object()


class _Change:
    """One version under its row lock."""

    def __init__(self, cur, user: User, row: dict):
        self.cur, self.user, self.row, self.detail = cur, user, dict(row), {}

    def require(self, *statuses: str) -> None:
        if self.row["status"] not in statuses:
            raise Refused(f"not possible while the version is {self.row['status']}",
                          code="wrong_step")

    def require_current_simulation(self) -> None:
        self.cur.execute("SELECT version FROM rule_versions WHERE status = 'active' FOR UPDATE")
        if self.row["simulated_against"] != self.cur.fetchone()["version"]:
            raise Refused("the rules in force changed since the simulation; run it again",
                          code="simulate_again")

    def author(self) -> None:
        if self.user.id not in self.row["author_ids"]:
            self.set(author_ids=[*self.row["author_ids"], self.user.id])

    def set(self, **columns) -> None:
        # Column names are literals in this module; values are parameters.
        assignments = ", ".join(f"{name} = {'NOW()' if value is _NOW else '%s'}"
                                for name, value in columns.items())
        self.cur.execute(
            f"UPDATE rule_versions SET {assignments} WHERE version = %s RETURNING *",
            (*(value for value in columns.values() if value is not _NOW), self.row["version"]))
        self.row = dict(self.cur.fetchone())


@contextmanager
def _change(version: int, revision: int, user: User, action: str, dsn: str = None):
    try:
        if not user.has(Role.DETECTION_MANAGER):
            raise Forbidden("your role does not allow this", code="role")
        with connect(dsn) as conn, conn.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT * FROM rule_versions WHERE version = %s FOR UPDATE", (version,))
            row = cur.fetchone()
            if row is None:
                raise NotFound(f"no rules version {version}", code="not_found")
            if row["revision"] != revision:
                raise Refused("this version changed since you opened it", code="stale")
            change = _Change(cur, user, row)
            yield change
            change.set(revision=revision + 1)
            audit.record(cur, user, action, version=version, **change.detail)
    except Refused as refusal:
        audit.record_now(user, action, dsn, result="denied", version=version, why=str(refusal))
        raise


# ---- publishing -------------------------------------------------------------------------------

def publish(dsn: str = None) -> bool:
    """Put the rules in force where scoring reads them. False when Redis is unreachable."""
    try:
        document = active(dsn).model_dump_json()
        client = redis.Redis(host=os.getenv("REDIS_HOST", "redis"),
                             port=int(os.getenv("REDIS_PORT", "6379")),
                             password=os.getenv("REDIS_PASSWORD") or None,
                             ssl=os.getenv("REDIS_SSL", "false").lower() == "true",
                             socket_timeout=2, socket_connect_timeout=2)
        with client:
            client.set(ACTIVE_KEY, document)
        return True
    except (redis.RedisError, psycopg2.Error) as exc:
        logger.warning("rules not published, will retry: %s", exc)
        return False


def keep_published(stop: threading.Event) -> None:
    """Publish again and again, so an outage or an emptied Redis repairs itself."""
    while not stop.is_set():
        publish()
        stop.wait(PUBLISH_SECONDS)
