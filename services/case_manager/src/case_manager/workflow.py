"""What people do to a case, and the rules that say who may do it when.

Every action names the version of the case it was based on, takes the row lock, checks role,
status and ownership, and writes its audit record in the same transaction. A refused action is
recorded too.
"""
from __future__ import annotations

import secrets
from contextlib import contextmanager
from datetime import datetime, timezone

import psycopg2.extras

from fincrime_core.contracts.case import Case, CaseOutcome, CaseStatus as S
from case_manager import audit, deadlines, llm, tipping_off
from case_manager.auth import Role, User
from case_manager.store import connect

LEANINGS = ("suspicious", "not_suspicious", "unsure")

# Conclusions that end the case at once. "suspicious" starts a report instead.
CLOSING = {"not_suspicious": CaseOutcome.FALSE_POSITIVE, "inconclusive": CaseOutcome.INCONCLUSIVE}

# Who works a case before it is handed over for approval.
WORKABLE = (S.IN_REVIEW, S.WAITING_INFO, S.DRAFTING)


class Refused(Exception):
    """The action is not allowed. `status` is the HTTP status, `code` what the console translates."""

    status = 409

    def __init__(self, message: str, code: str = "refused", words: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.words = words or []


class NotFound(Refused):
    status = 404


class Forbidden(Refused):
    status = 403


class Invalid(Refused):
    status = 422


class _Change:
    """One case under its row lock."""

    def __init__(self, cur, user: User, action: str, row: dict):
        self.cur, self.user, self.action, self.row = cur, user, action, row
        self.case = Case(**row)
        self.detail: dict = {}
        # For an action that leaves the case as it was on everybody's screen.
        self.keep_version = False

    def require_status(self, *allowed: S) -> None:
        if self.case.status not in allowed:
            raise Refused(f"cannot {self.action} a case that is {self.case.status.value}",
                          code="wrong_step")

    def require_role(self, *roles: Role) -> None:
        if not self.user.has(*roles):
            raise Forbidden("your role does not allow this", code="role")

    def require_assignee(self) -> None:
        self.require_role(Role.INVESTIGATOR)
        if self.case.assignee_id != self.user.id:
            raise Forbidden(f"this case is worked by {self.case.assignee or 'nobody yet'}",
                            code="not_yours")

    def require_no_part_in_it(self) -> None:
        """Someone who concluded or drafted the case may not approve it, even after a handover."""
        self.cur.execute(
            "SELECT 1 FROM audit_events WHERE case_id = %s AND actor_id = %s AND result = 'done'"
            " AND action IN ('conclude', 'submit') LIMIT 1", (self.case.case_id, self.user.id))
        if self.cur.fetchone() or self.user.id == self.case.drafter_id:
            raise Forbidden("the person who prepared a case cannot approve it", code="own_work")

    def set(self, **columns) -> None:
        # Column names are literals in this module; values are parameters.
        assignments = ", ".join(f"{name} = %s" for name in columns)
        self.cur.execute(f"UPDATE cases SET {assignments} WHERE case_id = %s RETURNING *",
                         (*columns.values(), self.case.case_id))
        self.row = self.cur.fetchone()

    def set_deadline(self, suspected_at: datetime | None, crime_signs_at: datetime | None) -> None:
        due_at, reason = deadlines.of_case(self.row["evidence_due_at"],
                                           self.row["evidence_due_reason"],
                                           suspected_at, crime_signs_at)
        self.set(suspected_at=suspected_at, crime_signs_at=crime_signs_at,
                 due_at=due_at, due_reason=reason)


@contextmanager
def change_case(case_id: str, version: int | None, user: User, action: str, dsn: str = None):
    """Lock the case, let the caller change it, then bump the version and write the audit record.

    `version=None` is for actions that do not depend on what the user had on screen.
    """
    try:
        with connect(dsn) as conn, conn.cursor(
                cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT * FROM cases WHERE case_id = %s FOR UPDATE", (case_id,))
            row = cur.fetchone()
            if row is None:
                raise NotFound(f"no case {case_id}", code="not_found")
            if version is not None and version != row["version"]:
                raise Refused(f"the case changed since you opened it (version {row['version']}, "
                              f"you had {version}); reload and look again", code="stale")
            change = _Change(cur, user, action, row)
            before = change.case.status
            yield change
            if not change.keep_version:
                change.set(version=row["version"] + 1, updated_at=_now())
            after = change.row["status"]
            if after != before.value:
                change.detail.update({"from": before.value, "to": after})
            audit.record(cur, user, action, case_id=case_id, party_id=row["party_id"],
                         **change.detail)
    except Refused as refusal:
        audit.record_now(user, action, dsn, case_id=case_id, result="denied", why=str(refusal))
        raise


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _required(text: str, what: str) -> str:
    if not text or not text.strip():
        raise Invalid(f"{what} is required", code="missing_text")
    return text.strip()


def _text(action: str, value: str, what: str, user: User, case_id: str, dsn: str) -> str:
    """Validate a required text before taking the lock, and record a refusal."""
    try:
        return _required(value, what)
    except Invalid as refusal:
        audit.record_now(user, action, dsn, case_id=case_id, result="denied", why=str(refusal))
        raise


def claim_next(user: User, dsn: str = None) -> Case | None:
    """Give the caller the most urgent case nobody has. None when the queue is empty."""
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        # SKIP LOCKED: two people pressing the button at once get two different cases.
        cur.execute("SELECT case_id FROM cases WHERE status = 'new'"
                    " ORDER BY due_at, risk_score DESC LIMIT 1 FOR UPDATE SKIP LOCKED")
        row = cur.fetchone()
        if row is None:
            return None
        cur.execute("UPDATE cases SET status = 'in_review', assignee_id = %s, assignee = %s,"
                    " version = version + 1, updated_at = NOW() WHERE case_id = %s RETURNING *",
                    (user.id, user.username, row["case_id"]))
        case = Case(**cur.fetchone())
        audit.record(cur, user, "claim", case_id=case.case_id, party_id=case.party_id)
        return case


def assign(case_id: str, version: int, username: str, user: User, dsn: str = None) -> Case:
    """Give the case to an investigator who has signed in before."""
    with change_case(case_id, version, user, "assign", dsn) as change:
        change.require_role(Role.DETECTION_MANAGER)
        change.require_status(S.NEW, *WORKABLE)
        change.cur.execute("SELECT user_id, roles FROM staff WHERE username = %s", (username,))
        staff = change.cur.fetchone()
        if staff is None or Role.INVESTIGATOR.value not in staff["roles"]:
            raise Invalid(f"{username} is not an investigator who has signed in",
                          code="unknown_investigator")
        status = S.IN_REVIEW if change.case.status is S.NEW else change.case.status
        change.set(assignee_id=staff["user_id"], assignee=username, status=status.value)
        change.detail["assignee"] = username
    return Case(**change.row)


def assess(case_id: str, version: int, leaning: str, reason: str, user: User,
           dsn: str = None) -> Case:
    """Record what the investigator thinks from the evidence alone. Opens the scores to them.

    Final: a second look after seeing the scores would not be independent of them.
    """
    if leaning not in LEANINGS:
        raise Invalid(f"leaning must be one of {', '.join(LEANINGS)}")
    reason = _text("assess", reason, "a reason", user, case_id, dsn)
    with change_case(case_id, version, user, "assess", dsn) as change:
        change.require_assignee()
        change.require_status(*WORKABLE)
        change.cur.execute(
            "INSERT INTO assessments (case_id, user_id, username, leaning, reason,"
            " scores_were_visible) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (case_id, user.id, user.username, leaning, reason,
             change.row["score_display"] == "immediate"))
        if change.cur.rowcount == 0:
            raise Refused("you already recorded your assessment of this case",
                          code="already_assessed")
        change.detail["leaning"] = leaning
        # From here on they may see it, so have it ready.
        if llm.enabled():
            _start_brief(change)
    return Case(**change.row)


def _start_brief(change: _Change) -> None:
    from case_manager.assistant import runs

    change.cur.execute("SELECT 1 FROM assistant_runs WHERE case_id = %s AND task = 'brief'"
                       " LIMIT 1", (change.case.case_id,))
    if change.cur.fetchone() is None:
        runs.enqueue_in(change.cur, change.case.case_id, "brief", change.user)


def conclude(case_id: str, version: int, conclusion: str, reason: str, crime_signs: bool,
             user: User, dsn: str = None) -> Case:
    """Close the case, or start a report. Can be changed until the report is submitted."""
    if conclusion != "suspicious" and conclusion not in CLOSING:
        raise Invalid(f"conclusion must be suspicious, {' or '.join(CLOSING)}")
    if crime_signs and conclusion != "suspicious":
        raise Invalid("a case with signs of a crime cannot be closed as not suspicious")
    reason = _text("conclude", reason, "a reason", user, case_id, dsn)
    with change_case(case_id, version, user, "conclude", dsn) as change:
        change.require_assignee()
        change.require_status(S.IN_REVIEW, S.DRAFTING)
        change.cur.execute("SELECT 1 FROM assessments WHERE case_id = %s AND user_id = %s",
                           (case_id, user.id))
        if change.cur.fetchone() is None:
            raise Refused("record your own assessment before the conclusion", code="assess_first")
        change.detail.update(conclusion=conclusion, crime_signs=crime_signs)
        if conclusion in CLOSING:
            change.set(status=S.CLOSED.value, outcome=CLOSING[conclusion].value,
                       outcome_reason=reason, closed_at=_now())
        else:
            # The clocks start once. Concluding again does not buy more time.
            now = _now()
            change.set_deadline(change.case.suspected_at or now,
                                change.case.crime_signs_at or (now if crime_signs else None))
            change.set(status=S.DRAFTING.value, outcome_reason=reason)
    return Case(**change.row)


def submit(case_id: str, version: int, user: User, dsn: str = None) -> Case:
    """Send the saved report to the second person. Refused while a required part is empty."""
    from case_manager import report

    with change_case(case_id, version, user, "submit", dsn) as change:
        change.require_assignee()
        change.require_status(S.DRAFTING)
        content = report.freeze(change.cur, change.row, dsn)
        # Cleared together: the new drafter may be someone who approved an earlier draft.
        change.set(status=S.PENDING_CONTROL.value, report_summary=content.grounds,
                   return_reason=None, drafter_id=user.id, drafter=user.username,
                   controller_id=None, controller=None, signer_id=None, signer=None)
    return Case(**change.row)


def approve(case_id: str, version: int, user: User, dsn: str = None) -> Case:
    """Sign as controller, then as legal representative. One person may hold both roles."""
    with change_case(case_id, version, user, "approve", dsn) as change:
        change.require_status(S.PENDING_CONTROL, S.PENDING_SIGNATURE)
        if change.case.status is S.PENDING_CONTROL:
            change.require_role(Role.CONTROLLER)
            change.require_no_part_in_it()
            change.set(status=S.PENDING_SIGNATURE.value, controller_id=user.id,
                       controller=user.username)
        else:
            change.require_role(Role.LEGAL_REPRESENTATIVE)
            change.require_no_part_in_it()
            change.set(status=S.READY_TO_FILE.value, signer_id=user.id, signer=user.username)
    return Case(**change.row)


def send_back(case_id: str, version: int, reason: str, user: User, dsn: str = None) -> Case:
    reason = _text("return", reason, "a reason", user, case_id, dsn)
    with change_case(case_id, version, user, "return", dsn) as change:
        change.require_status(S.PENDING_CONTROL, S.PENDING_SIGNATURE)
        change.require_role(Role.CONTROLLER if change.case.status is S.PENDING_CONTROL
                            else Role.LEGAL_REPRESENTATIVE)
        change.set(status=S.DRAFTING.value, return_reason=reason, controller_id=None,
                   controller=None)
        change.detail["reason"] = reason
    return Case(**change.row)


def file_report(case_id: str, version: int, confirmation_code: str, user: User,
                dsn: str = None) -> Case:
    """Record that a person sent the report. The platform never sends one itself."""
    code = _text("file", confirmation_code, "the confirmation code", user, case_id, dsn)
    with change_case(case_id, version, user, "file", dsn) as change:
        change.require_status(S.READY_TO_FILE)
        if not user.has(Role.LEGAL_REPRESENTATIVE):
            change.require_assignee()
        change.set(status=S.FILED.value, confirmation_code=code, closed_at=_now(),
                   outcome=CaseOutcome.ESCALATED.value)
        change.detail["confirmation_code"] = code
    return Case(**change.row)


def snooze(case_id: str, version: int, until: datetime, reason: str, user: User,
           dsn: str = None) -> Case:
    """Put the case aside until a time before its deadline. The legal clock keeps running."""
    reason = _text("snooze", reason, "a reason", user, case_id, dsn)
    with change_case(case_id, version, user, "snooze", dsn) as change:
        change.require_assignee()
        change.require_status(S.IN_REVIEW)
        _check_until(until, change.case, "snooze")
        change.set(status=S.WAITING_INFO.value, snoozed_until=until)
        change.detail.update(until=until, reason=reason)
    return Case(**change.row)


def resume(case_id: str, version: int, user: User, dsn: str = None) -> Case:
    with change_case(case_id, version, user, "resume", dsn) as change:
        change.require_assignee()
        change.require_status(S.WAITING_INFO)
        change.set(status=S.IN_REVIEW.value, snoozed_until=None)
    return Case(**change.row)


def wake_snoozed(dsn: str = None) -> int:
    """Return cases whose waiting time is over to their investigator."""
    with connect(dsn) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("UPDATE cases SET status = 'in_review', snoozed_until = NULL,"
                    " version = version + 1, updated_at = NOW()"
                    " WHERE status = 'waiting_info' AND snoozed_until <= NOW()"
                    " RETURNING case_id, party_id")
        woken = cur.fetchall()
        for row in woken:
            audit.record(cur, audit.SYSTEM, "resume", **row)
    return len(woken)


def _check_until(until: datetime, case: Case, what: str) -> None:
    if until.tzinfo is None:
        raise Invalid("the time needs a time zone", code="bad_date")
    if until <= _now():
        raise Invalid(f"cannot {what} until a time in the past", code="date_in_the_past")
    if until > case.due_at:
        raise Invalid(f"cannot {what} past the deadline, {case.due_at.isoformat()}",
                      code="after_deadline")


def ask_branch(case_id: str, version: int, recipient: str, question: str, due_at: datetime,
               user: User, dsn: str = None) -> dict:
    """Ask a branch for information, and wait for the answer or the date."""
    recipient = _text("ask_branch", recipient, "a recipient", user, case_id, dsn)
    question = _text("ask_branch", question, "a question", user, case_id, dsn)
    with change_case(case_id, version, user, "ask_branch", dsn) as change:
        change.require_assignee()
        change.require_status(S.IN_REVIEW, S.WAITING_INFO)
        # The recipient field travels too, so it is checked as well.
        leaks = tipping_off.violations(f"{question}\n{recipient}")
        if leaks:
            raise Invalid(f"this wording could reveal the case: {', '.join(leaks)}",
                          code="reveals_case", words=leaks)
        _check_until(due_at, change.case, "wait")
        request_id = f"req_{secrets.token_hex(8)}"
        change.cur.execute(
            "INSERT INTO information_requests (request_id, case_id, recipient, question, due_at,"
            " asked_by_id, asked_by) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING *",
            (request_id, case_id, recipient, question, due_at, user.id, user.username))
        request = dict(change.cur.fetchone())
        waiting_until = max(filter(None, (due_at, change.case.snoozed_until)))
        change.set(status=S.WAITING_INFO.value, snoozed_until=waiting_until)
        change.detail.update(request_id=request_id, recipient=recipient, due_at=due_at)
    return request


def record_answer(case_id: str, request_id: str, answer: str, user: User, dsn: str = None) -> dict:
    """Store the branch's answer. The case returns to review once nothing is outstanding."""
    answer = _text("record_answer", answer, "an answer", user, case_id, dsn)
    with change_case(case_id, None, user, "record_answer", dsn) as change:
        change.require_assignee()
        change.require_status(*WORKABLE)
        change.cur.execute(
            "UPDATE information_requests SET answer = %s, answered_at = NOW() WHERE request_id = %s"
            " AND case_id = %s AND answered_at IS NULL RETURNING *", (answer, request_id, case_id))
        row = change.cur.fetchone()
        if row is None:
            raise Refused("no such request, or it is already answered", code="already_answered")
        request = dict(row)
        change.cur.execute("SELECT 1 FROM information_requests WHERE case_id = %s"
                           " AND answered_at IS NULL LIMIT 1", (case_id,))
        if change.cur.fetchone() is None and change.case.status is S.WAITING_INFO:
            change.set(status=S.IN_REVIEW.value, snoozed_until=None)
        change.detail["request_id"] = request_id
    return request
