"""The assistant's queue, its budget and the report, against a real Postgres."""
import pytest

from case_manager import llm, report, store, workflow
from case_manager.assistant import checks, evidence, runs, tasks, worker
from case_manager.workflow import Forbidden, Invalid, Refused
from tests.integration.test_case_workflow_postgres import (HOA, LAN, MINH, QUANG, drafted,
                                                           new_case)  # noqa: F401

psycopg2 = pytest.importorskip("psycopg2")


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_API_KEY", "test")


@pytest.fixture
def case(new_case):  # noqa: F811
    return drafted(new_case)


def reply(monkeypatch, make=None, error=None):
    """Answer every task with something the checks accept, built from what was sent."""
    seen = []

    def complete(system, content, schema, masker, ledger, run_id=None):
        masker.check(system + content)
        seen.append(content)
        if error:
            raise error
        wanted = schema["properties"]
        line = {"text": "Có giao dịch cần xem.", "evidence": ["E1"]}
        if make:
            return make(line)
        if "sentences" in wanted:
            return {"answered": True, "sentences": [line]}
        if "description" in wanted:
            return {"description": [line, line], "grounds": [line], "crimes": ["rửa tiền"]}
        return {"supporting": [line], "against": [],
                "unknown": [{"text": "Chưa rõ mục đích.", "next_step": "Hỏi chi nhánh."}],
                "pattern": wanted["pattern"]["enum"][0],
                "suggestion": wanted["suggestion"]["enum"][0], "reason": "Vì dấu hiệu trên."}

    monkeypatch.setattr(llm, "complete", complete)
    return seen


def latest(case, task):
    return [run for run in runs.of_case(case.case_id) if run["task"] == task][-1]


def test_recording_an_assessment_has_the_brief_written(case, monkeypatch):
    reply(monkeypatch)
    assert latest(case, "brief")["status"] == "queued"
    assert worker.work(llm.PostgresLedger()) is True
    done = latest(case, "brief")
    assert done["status"] == "done"
    assert done["result"]["facts"][0]["id"] == "E1"
    assert done["evidence"] == evidence.fingerprint(evidence.load(store.get_row(case.case_id)))
    assert worker.work(llm.PostgresLedger()) is False


def test_nothing_is_queued_while_the_assistant_is_off(new_case, monkeypatch):  # noqa: F811
    monkeypatch.setenv("LLM_ENABLED", "false")
    assert runs.of_case(drafted(new_case).case_id) == []


def test_a_question_is_masked_and_answered(case, monkeypatch):
    seen = reply(monkeypatch)
    worker.work(llm.PostgresLedger())
    runs.enqueue(case.case_id, case.party_id, "question", LAN, "Số 0903123456 là của ai?")
    worker.work(llm.PostgresLedger())
    assert "0903123456" not in seen[-1]
    assert latest(case, "question")["result"]["answered"] is True


@pytest.mark.parametrize("error,failure", [
    (llm.Unavailable("Timeout"), "unavailable"), (llm.OverBudget("spent"), "over_budget"),
    (worker.Leak("found one"), "leak"), (KeyError("a bug"), "unavailable")])
def test_a_failure_is_recorded_and_the_worker_goes_on(case, monkeypatch, error, failure):
    reply(monkeypatch, error=error)
    assert worker.work(llm.PostgresLedger()) is True
    assert latest(case, "brief")["failure"] == failure


def test_a_stopped_run_throws_its_answer_away(case, monkeypatch):
    run_id = latest(case, "brief")["run_id"]

    def stop_meanwhile(line):
        runs.stop(case.case_id, case.party_id, run_id, LAN)
        return {"supporting": [line], "against": [], "unknown": [
            {"text": "Chưa rõ.", "next_step": "Hỏi."}], "reason": "Vì vậy.",
            "pattern": "SCATTER", "suggestion": "look_further"}

    reply(monkeypatch, make=stop_meanwhile)
    worker.work(llm.PostgresLedger())
    stopped = latest(case, "brief")
    assert (stopped["status"], stopped["result"]) == ("stopped", None)


def test_one_brief_at_a_time(case):
    with pytest.raises(Refused) as refusal:
        runs.enqueue(case.case_id, case.party_id, "brief", LAN)
    assert refusal.value.code == "assistant_busy"


def test_a_run_left_by_a_dead_worker_is_given_up(case, sql):
    runs.claim()
    sql("UPDATE assistant_runs SET started_at = NOW() - INTERVAL '1 hour'")
    assert runs.claim() is None
    assert latest(case, "brief")["failure"] == "unavailable"


def test_the_day_has_one_budget_for_every_worker(case_db, monkeypatch):
    monkeypatch.setattr(llm, "DAILY_BUDGET_USD", 0.01)
    first, second = llm.PostgresLedger(), llm.PostgresLedger()
    call = first.reserve("m", 0.006, None)
    with pytest.raises(llm.OverBudget):
        second.reserve("m", 0.006, None)
    # The call cost less than was booked, so there is room again.
    first.settle(call, 0.001, llm.Usage())
    second.reserve("m", 0.006, None)


# ---- the report ---------------------------------------------------------------------------------

FULL = report.Content(clauses=["28.2"], description="A chuyển cho B.", grounds="Vì lạ.",
                      completed=True)


def test_a_report_with_an_empty_part_cannot_be_submitted(case):
    with pytest.raises(Invalid) as refusal:
        workflow.submit(case.case_id, case.version, LAN)
    assert refusal.value.words == ["clauses", "completed", "description", "grounds"]
    report.save(case.case_id, 0, FULL.model_copy(update={"grounds": "  "}), LAN)
    with pytest.raises(Invalid) as refusal:
        workflow.submit(case.case_id, case.version, LAN)
    assert refusal.value.words == ["grounds"]


def test_two_windows_do_not_overwrite_each_other(case):
    assert report.save(case.case_id, 0, FULL, LAN) == 1
    with pytest.raises(Refused):
        report.save(case.case_id, 0, FULL, LAN)
    with pytest.raises(Forbidden):
        report.save(case.case_id, 1, FULL, MINH)


def test_the_totals_are_the_table_added_up(case):
    transactions = report.read(store.get_row(case.case_id))["transactions"]
    assert transactions["count"] == 1
    for total in transactions["totals"]:
        assert total["amount"] == sum(
            row["amount"] for row in transactions["flows"]
            if (row["direction"], row["currency"]) == (total["direction"], total["currency"]))


def test_the_approvers_sign_what_was_submitted(case, sql):
    report.save(case.case_id, 0, FULL, LAN)
    sent = workflow.submit(case.case_id, case.version, LAN)
    sql("UPDATE case_reports SET content = '{\"grounds\": \"changed later\"}'")
    signed = workflow.approve(sent.case_id, sent.version, HOA)
    workflow.approve(signed.case_id, signed.version, QUANG)
    shown = report.read(store.get_row(case.case_id))
    assert shown["content"]["grounds"] == "Vì lạ."
    assert shown["signatures"] == {"drafter": "lan", "controller": "hoa", "signer": "quang"}


def test_the_draft_suggests_the_clause_from_the_evidence_not_the_model(case, monkeypatch):
    reply(monkeypatch)
    worker.work(llm.PostgresLedger())
    runs.enqueue(case.case_id, case.party_id, "report", LAN)
    worker.work(llm.PostgresLedger())
    draft = latest(case, "report")["result"]
    assert draft["clauses"] == ["28.2"]
    # Nothing enters the report until a person puts it there.
    assert report.read(store.get_row(case.case_id))["content"]["description"] == ""


def test_the_vocabulary_of_the_prompt_and_the_form_agree():
    assert set(tasks.CRIMES) >= set(report.Content(crimes=["rửa tiền"]).crimes)
    assert checks.FACT_ID.search("E1")
