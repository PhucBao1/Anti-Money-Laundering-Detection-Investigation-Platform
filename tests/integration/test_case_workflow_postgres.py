"""Who may do what to a case, and when, against a real Postgres."""
import threading
from datetime import datetime, timedelta, timezone

import pytest

from case_manager import audit, report, staff, store, views, workflow
from case_manager.auth import Role, User
from case_manager.workflow import Forbidden, Invalid, NotFound, Refused
from fincrime_core.contracts.alert import Alert
from fincrime_core.contracts.case import CaseStatus
from tests.factories import decision_event

psycopg2 = pytest.importorskip("psycopg2")


def user(name, *roles):
    return User(id=f"id-{name}", username=name, roles=frozenset(roles))


LAN = user("lan", Role.INVESTIGATOR)
MINH = user("minh", Role.INVESTIGATOR)
HOA = user("hoa", Role.CONTROLLER)
QUANG = user("quang", Role.LEGAL_REPRESENTATIVE)
THU = user("thu", Role.DETECTION_MANAGER)
SON = user("son", Role.AUDITOR)


@pytest.fixture
def new_case(case_db):
    numbers = iter(range(1000))

    def make(sender=None, **overrides):
        n = next(numbers)
        now = datetime.now(timezone.utc).isoformat()
        event = decision_event(**{"transaction_id": f"t{n}", "sender_node": sender or f"1_A{n}",
                                  "event_time": now, "timestamp": now, **overrides})
        return store.get(store.add_alert(Alert.from_audit_event(event)))
    return make


def reviewed(new_case, by=LAN):
    new_case()
    case = workflow.claim_next(by)
    return workflow.assess(case.case_id, case.version, "suspicious", "fan-out to 47 accounts", by)


def drafted(new_case, by=LAN, crime_signs=False):
    case = reviewed(new_case, by)
    return workflow.conclude(case.case_id, case.version, "suspicious", "no business reason",
                             crime_signs, by)


def submit(case, by):
    """Write the report and send it on."""
    written = report.read(store.get_row(case.case_id))
    report.save(case.case_id, written["revision"], report.Content(
        clauses=["28.2"], description="who paid whom", grounds="why", completed=True), by)
    return workflow.submit(case.case_id, case.version, by)


def submitted(new_case, by=LAN):
    case = drafted(new_case, by)
    return submit(case, by)


def denied(case_id):
    return [(e["actor"], e["action"]) for e in audit.of_case(case_id) if e["result"] == "denied"]


def test_from_alert_to_filed_report(new_case):
    case = submitted(new_case)
    case = workflow.approve(case.case_id, case.version, HOA)
    case = workflow.approve(case.case_id, case.version, QUANG)
    assert case.status is CaseStatus.READY_TO_FILE
    case = workflow.file_report(case.case_id, case.version, "CUC-2026-001", LAN)

    assert (case.status, case.outcome) == ("filed", "escalated")
    assert (case.drafter, case.controller, case.signer) == ("lan", "hoa", "quang")
    done = [e["action"] for e in reversed(audit.of_case(case.case_id))]
    assert done == ["case_opened", "claim", "assess", "conclude", "save_report", "submit", "approve", "approve",
                    "file"]


def test_closing_a_case_that_is_not_suspicious(new_case):
    case = reviewed(new_case)
    case = workflow.conclude(case.case_id, case.version, "not_suspicious", "payroll", False, LAN)
    assert (case.status, case.outcome, case.outcome_reason) == ("closed", "false_positive", "payroll")
    with pytest.raises(Refused):
        workflow.conclude(case.case_id, case.version, "suspicious", "changed my mind", False, LAN)


def test_nobody_approves_their_own_report(new_case):
    both = user("lan", Role.INVESTIGATOR, Role.CONTROLLER, Role.LEGAL_REPRESENTATIVE)
    case = submitted(new_case, by=both)
    with pytest.raises(Forbidden, match="prepared"):
        workflow.approve(case.case_id, case.version, both)

    case = workflow.approve(case.case_id, case.version, HOA)
    with pytest.raises(Forbidden, match="prepared"):
        workflow.approve(case.case_id, case.version, both)
    assert denied(case.case_id) == [("lan", "approve"), ("lan", "approve")]


def test_handing_the_case_over_does_not_let_its_author_approve(new_case):
    author = user("hoa", Role.INVESTIGATOR, Role.CONTROLLER)
    staff.remember(MINH)
    case = drafted(new_case, by=author)
    case = workflow.assign(case.case_id, case.version, "minh", THU)
    case = submit(case, MINH)
    with pytest.raises(Forbidden, match="prepared"):
        workflow.approve(case.case_id, case.version, author)


def test_the_database_refuses_self_approval_too(new_case, sql):
    case = submitted(new_case)
    with pytest.raises(psycopg2.errors.CheckViolation):
        sql("UPDATE cases SET controller_id = drafter_id WHERE case_id = %s", case.case_id)


def test_controller_and_legal_representative_may_be_one_person(new_case):
    both = user("hoa", Role.CONTROLLER, Role.LEGAL_REPRESENTATIVE)
    case = submitted(new_case)
    case = workflow.approve(case.case_id, case.version, both)
    assert workflow.approve(case.case_id, case.version, both).status == "ready_to_file"


@pytest.mark.parametrize("person", [LAN, QUANG, THU, SON], ids=lambda u: u.username)
def test_only_a_controller_signs_first(new_case, person):
    case = submitted(new_case)
    with pytest.raises(Forbidden):
        workflow.approve(case.case_id, case.version, person)
    assert store.get(case.case_id).status == "pending_control"


def test_a_returned_report_needs_both_signatures_again(new_case):
    case = submitted(new_case)
    case = workflow.approve(case.case_id, case.version, HOA)
    case = workflow.send_back(case.case_id, case.version, "name the counterparties", QUANG)
    assert (case.status, case.controller, case.return_reason) == (
        "drafting", None, "name the counterparties")
    assert [c["case_id"] for c in views.queue("returned", LAN)] == [case.case_id]
    case = submit(case, LAN)
    assert case.status == "pending_control" and case.return_reason is None


def test_a_stale_screen_cannot_overwrite_a_newer_change(new_case):
    case = reviewed(new_case)
    store.add_alert(Alert.from_audit_event(decision_event(
        transaction_id="late", sender_node="1_A0")))
    with pytest.raises(Refused, match="changed since"):
        workflow.conclude(case.case_id, case.version, "not_suspicious", "payroll", False, LAN)
    assert store.get(case.case_id).status == "in_review"


def test_only_the_assignee_works_the_case(new_case):
    case = reviewed(new_case)
    with pytest.raises(Forbidden, match="worked by lan"):
        workflow.conclude(case.case_id, case.version, "not_suspicious", "x", False, MINH)


def test_two_people_never_claim_the_same_case(new_case):
    for _ in range(6):
        new_case()
    barrier, claimed = threading.Barrier(6), []

    def claim(n):
        barrier.wait()
        claimed.append(workflow.claim_next(user(f"u{n}", Role.INVESTIGATOR)))

    threads = [threading.Thread(target=claim, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len({case.case_id for case in claimed}) == 6
    assert workflow.claim_next(LAN) is None


def test_the_nearest_deadline_comes_before_the_highest_score(new_case):
    risky = new_case(risk_score=0.99)
    urgent = new_case(risk_score=0.51, event_time=(
        datetime.now(timezone.utc) - timedelta(days=30)).isoformat())
    assert [c["case_id"] for c in views.queue("unassigned", LAN)] == [urgent.case_id, risky.case_id]
    assert workflow.claim_next(LAN).case_id == urgent.case_id


def test_signs_of_a_crime_leave_24_hours_and_the_clock_does_not_restart(new_case):
    case = drafted(new_case, crime_signs=True)
    assert case.due_at <= case.crime_signs_at + timedelta(hours=24)
    again = workflow.conclude(case.case_id, case.version, "suspicious", "more detail", True, LAN)
    assert (again.crime_signs_at, again.suspected_at, again.due_at) == (
        case.crime_signs_at, case.suspected_at, case.due_at)


def test_snoozing_never_passes_the_deadline_and_wakes_up(new_case, sql):
    case = reviewed(new_case)
    with pytest.raises(Invalid, match="deadline"):
        workflow.snooze(case.case_id, case.version, case.due_at + timedelta(minutes=1), "wait", LAN)
    until = datetime.now(timezone.utc) + timedelta(minutes=5)
    snoozed = workflow.snooze(case.case_id, case.version, until, "waiting for a statement", LAN)
    assert snoozed.status == "waiting_info" and snoozed.due_at == case.due_at

    assert workflow.wake_snoozed() == 0
    sql("UPDATE cases SET snoozed_until = NOW()")
    assert workflow.wake_snoozed() == 1
    assert store.get(case.case_id).status == "in_review"


def test_asking_a_branch(new_case):
    case = reviewed(new_case)
    due = datetime.now(timezone.utc) + timedelta(minutes=30)
    with pytest.raises(Invalid, match="rua tien"):
        workflow.ask_branch(case.case_id, case.version, "Chi nhánh 5",
                            "Khách này nghi rửa tiền, nhờ kiểm tra", due, LAN)
    assert denied(case.case_id) == [("lan", "ask_branch")]

    request = workflow.ask_branch(case.case_id, case.version, "Chi nhánh 5",
                                  "Nhờ gửi hợp đồng của khoản chuyển ngày 3/12", due, LAN)
    assert store.get(case.case_id).status == "waiting_info"
    workflow.record_answer(case.case_id, request["request_id"], "Đã nhận hợp đồng", LAN)
    assert store.get(case.case_id).status == "in_review"
    with pytest.raises(Refused, match="already answered"):
        workflow.record_answer(case.case_id, request["request_id"], "lần hai", LAN)


def test_scores_open_only_after_ones_own_assessment(new_case):
    new_case()
    case = workflow.claim_next(LAN)
    row = store.get_row(case.case_id)
    assert not views.may_see_scores(row, LAN)
    assert not views.may_see_scores(row, user("lan", Role.INVESTIGATOR, Role.AUDITOR))
    with pytest.raises(Refused, match="assessment"):
        workflow.conclude(case.case_id, case.version, "not_suspicious", "x", False, LAN)

    case = workflow.assess(case.case_id, case.version, "unsure", "one large payment", LAN)
    assert views.may_see_scores(store.get_row(case.case_id), LAN)
    assert not views.may_see_scores(store.get_row(case.case_id), MINH)
    with pytest.raises(Refused, match="already recorded"):
        workflow.assess(case.case_id, case.version, "suspicious", "the score is high", LAN)


def test_nothing_an_investigator_reads_first_contains_a_score(new_case):
    new_case()
    case = workflow.claim_next(LAN)
    row = store.get_row(case.case_id)
    shown = repr((views.queue("mine", LAN), views.case_detail(row, LAN), views.home(LAN),
                  views.evidence(case.case_id), views.timeline(case.case_id)))
    for hidden in ("risk_score", "model_risk", "model_score", "rule_score", "top_features",
                   "llm_triage", "'decision'", "origin"):
        assert hidden not in shown, hidden


def test_the_log_cannot_be_changed(new_case, sql):
    new_case()
    for statement in ("UPDATE audit_events SET actor = 'x'", "DELETE FROM audit_events",
                      "TRUNCATE audit_events"):
        with pytest.raises(psycopg2.errors.RaiseException, match="append-only"):
            sql(statement)


def test_a_change_that_cannot_be_recorded_does_not_happen(new_case, monkeypatch):
    case = reviewed(new_case)

    def broken(*args, **kwargs):
        raise RuntimeError("log unavailable")

    monkeypatch.setattr(audit, "record", broken)
    with pytest.raises(RuntimeError):
        workflow.conclude(case.case_id, case.version, "not_suspicious", "payroll", False, LAN)
    assert store.get(case.case_id).status == "in_review"


def test_assignment_needs_a_known_investigator(new_case):
    case = new_case()
    staff._seen.clear()
    staff.remember(MINH)
    staff.remember(HOA)
    for name in ("nobody", "hoa"):
        with pytest.raises(Invalid):
            workflow.assign(case.case_id, case.version, name, THU)
    with pytest.raises(Forbidden):
        workflow.assign(case.case_id, case.version, "minh", LAN)
    case = workflow.assign(case.case_id, case.version, "minh", THU)
    assert (case.assignee, case.assignee_id, case.status) == ("minh", "id-minh", "in_review")


def test_an_unknown_case_is_refused_and_recorded(case_db):
    with pytest.raises(NotFound):
        workflow.approve("case_missing", 1, HOA)
    assert denied("case_missing") == [("hoa", "approve")]


def test_home_shows_each_role_its_own_work(new_case):
    case = submitted(new_case)
    new_case()
    sections = {who.username: {s["queue"]: s["count"] for s in views.home(who)["sections"]}
                for who in (LAN, HOA, QUANG, THU, SON)}
    assert sections == {
        "lan": {"returned": 0, "mine": 1, "waiting": 0, "unassigned": 1},
        "hoa": {"control": 1}, "quang": {"signature": 0, "filing": 0},
        "thu": {"overdue": 0, "unassigned": 1}, "son": {"overdue": 0}}
    assert views.home(THU)["workload"] == [{"assignee": "lan", "open": 1, "overdue": 0}]

    with pytest.raises(Forbidden):
        workflow.approve(case.case_id, case.version, LAN)
    assert [e["actor"] for e in views.home(SON)["refused_actions"]] == ["lan"]
