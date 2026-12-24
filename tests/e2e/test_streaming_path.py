"""Transactions sent to the ingestion API change how later transfers are scored.

    make up && make e2e

Needs Flink, which `make up-core` does not start.
"""
import os
import uuid

import pytest
import redis

from tests.e2e.platform_client import call, decide, transfer, wait_for

INGESTION_URL = f"http://localhost:{os.getenv('INGESTION_PORT', '8000')}"
FLINK_URL = f"http://localhost:{os.getenv('FLINK_PORT', '9081')}"


def _flink_job_is_running() -> bool:
    try:
        jobs = call(f"{FLINK_URL}/jobs/overview", timeout=3)[1].get("jobs", [])
    except (OSError, ValueError):
        return False
    return any(job["state"] == "RUNNING" for job in jobs)


pytestmark = pytest.mark.skipif(not _flink_job_is_running(),
                                reason="Flink job not running; run `make up`")


def test_a_fan_out_reaches_the_online_store_and_the_model():
    sender = ("31", f"E2E{uuid.uuid4().hex[:8].upper()}")
    node = "_".join(sender)
    store = redis.Redis(host="localhost", port=int(os.environ["REDIS_PORT"]),
                        password=os.environ["REDIS_PASSWORD"], decode_responses=True)
    before = decide(transfer(sender, ("77", "NEW"), 5_000.0))

    for i in range(12):
        status, body = call(f"{INGESTION_URL}/api/v1/transactions",
                            transfer(sender, (str(40 + i), f"RECV{i}"), 5_000.0 + i),
                            {"X-API-Key": os.environ["API_KEY"]})
        assert status < 300, body

    # Flink emits once its watermark passes, so later traffic from any account moves it along.
    def account_state():
        keys = [k for k in store.scan_iter(f"*{node}*") if store.type(k) == "hash"]
        states = [store.hgetall(k) for k in keys]
        return next((s for s in states if float(s.get("out_degree", 0)) == 12), None)

    state = wait_for(account_state, timeout=90, interval=2)
    assert float(state["out_amount"]) == pytest.approx(sum(5_000.0 + i for i in range(12)))

    after = decide(transfer(sender, ("77", "NEW"), 5_000.0))
    assert after["scores"]["gbm_margin"] != before["scores"]["gbm_margin"]
