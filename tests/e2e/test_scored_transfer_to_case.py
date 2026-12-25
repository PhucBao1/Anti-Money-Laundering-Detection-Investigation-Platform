"""From a scored transfer to a closed case, through the running services.

    make up-core && make e2e
"""
import pytest

from tests.e2e.platform_client import (CASES_URL, SCORING_URL, call, case_for, decide, is_ready,
                                       sign_in, transfer, wait_for)
from tests.e2e.test_golden_path import MULE_RECEIVER, MULE_SENDER, seeded_mule  # noqa: F401

pytestmark = pytest.mark.skipif(
    not is_ready(SCORING_URL, CASES_URL), reason="platform not up; run `make up-core`")


@pytest.fixture(scope="module")
def decision():
    return decide(transfer(MULE_SENDER, MULE_RECEIVER, 175_000.0))


@pytest.fixture(scope="module")
def investigator():
    return sign_in("lan.investigator")


@pytest.fixture(scope="module")
def case(decision, investigator):
    return wait_for(lambda: case_for(decision["transaction_id"], investigator))


def test_the_case_carries_what_the_model_saw(decision, case):
    assert decision["decision"] in {"REVIEW", "BLOCK"}
    assert case["decision"] == decision["decision"]
    for score in ("model_score", "rule_score", "model_risk"):
        assert case[score] == pytest.approx(decision["scores"][score])
    assert case["amount_paid"] == 175_000.0 and case["pay_currency"] == "US Dollar"
    assert case["rule_hits"] and case["top_features"] and case["event_time"]


def test_nobody_reads_the_case_without_the_right_role(case):
    url = f"{CASES_URL}/api/v1/cases/{case['case_id']}"
    assert call(url)[0] == 401
    assert call(url, headers=sign_in("vy.fraud"))[0] == 403


def test_the_investigator_who_signed_in_is_the_one_recorded(case, investigator):
    url = f"{CASES_URL}/api/v1/cases/{case['case_id']}/close"
    verdict = {"outcome": "confirmed_laundering", "notes": "end-to-end test"}

    assert call(url, verdict, sign_in("son.auditor"))[0] == 403
    status, closed = call(url, verdict, investigator)
    assert status == 200 and closed["assignee"] == "lan.investigator"
    assert call(url, verdict, investigator)[0] == 409
