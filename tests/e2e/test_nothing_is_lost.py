"""Stop one dependency at a time and check that every flagged transfer still reaches its customer's case.

Stops containers of the local `fincrime` compose project, so it only runs when asked to:

    make e2e-outages
"""
import os
import subprocess
import uuid
from contextlib import contextmanager

import pytest

from tests.e2e.platform_client import (CASES_URL, SCORING_URL, call, case_for, decide, evidence,
                                       is_ready, sign_in, transfer, wait_for)
from tests.e2e.test_golden_path import MULE_RECEIVER, MULE_SENDER, seeded_mule  # noqa: F401

pytestmark = [
    pytest.mark.skipif(os.getenv("E2E_OUTAGES") != "1", reason="set E2E_OUTAGES=1"),
    pytest.mark.skipif(not is_ready(SCORING_URL, CASES_URL), reason="platform not up")]

INGESTION_URL = f"http://localhost:{os.getenv('INGESTION_PORT', '8000')}"


def docker(action: str, service: str) -> None:
    subprocess.run(["docker", action, f"fincrime-{service}-1"], check=True, capture_output=True)


@contextmanager
def stopped(service: str):
    docker("stop", service)
    try:
        yield
    finally:
        docker("start", service)


def flag(count: int) -> list[str]:
    decisions = [decide(transfer(MULE_SENDER, MULE_RECEIVER, 150_000.0 + i)) for i in range(count)]
    assert all(d["decision"] in {"REVIEW", "BLOCK"} for d in decisions)
    return [d["transaction_id"] for d in decisions]


def assert_each_has_one_case(transaction_ids: list[str]) -> None:
    headers = sign_in("lan.investigator")
    wait_for(lambda: all(case_for(tx, headers) for tx in transaction_ids), timeout=120, interval=3)
    # All from one sender, so they must share one case, each stored once.
    cases = {case_for(tx, headers) for tx in transaction_ids}
    assert len(cases) == 1
    seen = [alert["transaction_id"] for alert in evidence(cases.pop(), headers)]
    assert [seen.count(tx) for tx in transaction_ids] == [1] * len(transaction_ids)


def test_kafka_down_while_scoring():
    with stopped("broker"):
        flagged = flag(5)
    assert_each_has_one_case(flagged)


def test_scoring_replaced_before_kafka_returns():
    with stopped("broker"):
        flagged = flag(5)
        docker("kill", "scoring-api")
        docker("start", "scoring-api")
    assert_each_has_one_case(flagged)


def test_case_database_down_while_consuming():
    with stopped("cases-db"):
        flagged = flag(5)
    assert_each_has_one_case(flagged)


def test_consumer_killed_between_events():
    docker("kill", "case-consumer")
    try:
        flagged = flag(5)
    finally:
        docker("start", "case-consumer")
    assert_each_has_one_case(flagged)


def test_ingestion_refuses_what_kafka_did_not_take():
    payment = transfer(("10", uuid.uuid4().hex[:9].upper()), ("20", "SHOP"), 100.0)
    headers = {"X-API-Key": os.environ["API_KEY"]}
    url = f"{INGESTION_URL}/api/v1/transactions"

    with stopped("broker"):
        assert call(url, payment, headers, timeout=60)[0] == 503
    wait_for(lambda: call(url, payment, headers, timeout=60)[0] < 300, timeout=90, interval=3)
