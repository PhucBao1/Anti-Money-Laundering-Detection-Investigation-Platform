"""From a scored transfer to a filed report, through the running services.

    make up-core && make e2e
"""
import pytest

from tests.e2e.platform_client import (CASES_URL, SCORING_URL, call, case_for, decide, evidence,
                                       is_ready, sign_in, transfer, wait_for)
from tests.e2e.test_golden_path import MULE_RECEIVER, MULE_SENDER, seeded_mule  # noqa: F401

pytestmark = pytest.mark.skipif(
    not is_ready(SCORING_URL, CASES_URL), reason="platform not up; run `make up-core`")

INVESTIGATOR = "lan.investigator"


@pytest.fixture(scope="module")
def decision():
    return decide(transfer(MULE_SENDER, MULE_RECEIVER, 175_000.0))


@pytest.fixture(scope="module")
def case_id(decision):
    headers = sign_in(INVESTIGATOR)
    return wait_for(lambda: case_for(decision["transaction_id"], headers))


def get(path: str, username: str) -> tuple[int, dict]:
    return call(f"{CASES_URL}/api/v1{path}", headers=sign_in(username))


def test_the_evidence_is_what_was_scored(decision, case_id):
    alert, = [a for a in evidence(case_id, sign_in(INVESTIGATOR))
              if a["transaction_id"] == decision["transaction_id"]]
    assert alert["amount_paid"] == 175_000.0 and alert["pay_currency"] == "US Dollar"
    assert alert["rule_hits"] and alert["event_time"]


def test_nobody_reads_the_case_without_the_right_role(case_id):
    assert call(f"{CASES_URL}/api/v1/cases/{case_id}")[0] == 401
    assert get(f"/cases/{case_id}", "vy.fraud")[0] == 403


def test_from_the_queue_to_a_filed_report(decision, case_id):
    """Four people, each with their own token, take the case to the end."""
    tokens = {}

    def act(actor: str, action: str, **body) -> tuple[int, dict]:
        headers = tokens.setdefault(actor, sign_in(actor))
        version = call(f"{CASES_URL}/api/v1/cases/{case_id}", headers=headers)[1]["version"]
        return call(f"{CASES_URL}/api/v1/cases/{case_id}{action}", {"version": version, **body},
                    headers)

    def step(*args, **body) -> dict:
        status, answer = act(*args, **body)
        assert status == 200, answer
        return answer

    get("/home", INVESTIGATOR)                      # signing in makes them assignable
    step("thu.manager", ":assign", username=INVESTIGATOR)

    assert get(f"/cases/{case_id}/scores", INVESTIGATOR)[0] == 409
    step(INVESTIGATOR, ":assess", leaning="suspicious", reason="paid dozens of new accounts")
    _, alerts = get(f"/cases/{case_id}/scores", INVESTIGATOR)
    assert any(alert["model_score"] == pytest.approx(decision["scores"]["model_score"])
               and alert["top_features"] for alert in alerts)

    step(INVESTIGATOR, ":conclude", conclusion="suspicious", reason="no business reason")
    status, answer = act(INVESTIGATOR, ":submit")
    assert (status, answer["code"]) == (422, "report_incomplete")
    status, report = call(f"{CASES_URL}/api/v1/cases/{case_id}/report", {
        "revision": 0, "content": {
            "clauses": ["28.2"], "description": "one account paid dozens of new ones",
            "grounds": "no business reason", "crimes": [], "completed": True}},
        tokens[INVESTIGATOR], method="PUT")
    assert status == 200 and report["missing"] == [], report
    step(INVESTIGATOR, ":submit")
    assert act(INVESTIGATOR, ":approve")[0] == 403
    step("hoa.controller", ":approve")
    step("quang.legal", ":approve")
    filed = step(INVESTIGATOR, ":file", confirmation_code="E2E-1")

    assert (filed["status"], filed["outcome"]) == ("filed", "escalated")
    assert [filed["drafter"], filed["controller"], filed["signer"]] == [
        INVESTIGATOR, "hoa.controller", "quang.legal"]
    _, log = get(f"/cases/{case_id}/audit", "son.auditor")
    assert [e["actor"] for e in log if e["result"] == "denied" and e["action"] == "approve"] == [
        INVESTIGATOR]
