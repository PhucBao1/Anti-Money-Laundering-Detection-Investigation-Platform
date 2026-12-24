"""
The Golden Path, end to end, against a live platform.

Everything else in this repo has been verified by hand once. This is what keeps the
happy path from silently breaking: a fraud-shaped transaction, scored by the running
service, must come back BLOCK or REVIEW; an ordinary one must come back ALLOW.

It talks to the scoring API over HTTP and seeds the online store the way the batch and
streaming paths do, so it exercises the real feature lookup, the real model, and the
real rules engine — not mocks. When the platform is not up (the usual case in unit CI)
every test skips rather than fails, so `pytest tests/` stays green without Docker.

    make up-core && make e2e
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone

import pytest

SCORING_URL = f"http://localhost:{os.getenv('SCORING_PORT', '8002')}"
API_KEY = os.environ.get("API_KEY", "")
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")

MULE_SENDER = ("66", "MULE_OUT")
MULE_RECEIVER = ("77", "MULE_IN")


def _reachable() -> bool:
    try:
        with urllib.request.urlopen(f"{SCORING_URL}/ready", timeout=2) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


pytestmark = pytest.mark.skipif(
    not _reachable(), reason="scoring API not up; run `make up-core` for the E2E path")


def _node(pair):
    return f"{pair[0]}_{pair[1]}"


@pytest.fixture(scope="module", autouse=True)
def seeded_mule():
    """Write a gather-scatter mule's state into Redis, as the pipeline would."""
    from services.feature_materializer.src.redis_sink import RedisFeatureSink

    sink = RedisFeatureSink(host=REDIS_HOST)
    sink.write_account_state(_node(MULE_SENDER),
                             {"out_degree": 1400, "out_amount": 9_200_000.0,
                              "in_degree": 1350, "in_amount": 9_000_000.0})
    sink.write_account_state(_node(MULE_RECEIVER),
                             {"out_degree": 0, "out_amount": 0.0,
                              "in_degree": 1350, "in_amount": 9_000_000.0})
    sink.write_features(_node(MULE_SENDER),
                        {"tx_count_1h": 90, "total_amount_1h": 8_000_000.0,
                         "avg_amount_1h": 88_888.0, "max_amount_1h": 300_000.0,
                         "distinct_receivers_1h": 47, "distinct_banks_1h": 30,
                         "cross_bank_ratio_1h": 1.0})
    sink.write_features(_node(MULE_RECEIVER),
                        {"tx_count_in_1h": 61, "total_amount_in_1h": 7_500_000.0,
                         "avg_amount_in_1h": 122_950.0, "distinct_senders_1h": 52,
                         "distinct_sender_banks_1h": 33})
    yield
    sink.delete_account_state(_node(MULE_SENDER))
    sink.delete_account_state(_node(MULE_RECEIVER))


def _decide(tx: dict) -> dict:
    request = urllib.request.Request(
        f"{SCORING_URL}/api/v1/decide", data=json.dumps(tx).encode(),
        headers={"Content-Type": "application/json", "X-API-Key": API_KEY}, method="POST")
    with urllib.request.urlopen(request, timeout=10) as response:
        assert response.status == 200
        return json.loads(response.read())


def _tx(from_bank, from_account, to_bank, to_account, amount) -> dict:
    return {
        "event_time": datetime.now(timezone.utc).isoformat(),
        "from_bank": from_bank, "from_account": from_account,
        "to_bank": to_bank, "to_account": to_account,
        "amount_paid": amount, "pay_currency": "US Dollar",
        "amount_received": amount, "recv_currency": "US Dollar",
        "payment_format": "wire",
    }


def test_the_decision_carries_a_score_and_an_explanation():
    result = _decide(_tx("10", "RETAIL_01", "20", "SHOP_42", 240.0))
    assert result["decision"] in {"APPROVE", "REVIEW", "BLOCK"}
    assert 0.0 <= result["risk_score"] <= 1.0
    assert result["top_features"], "a decision with no explanation is not shippable"
    assert result["latency_ms"] < 1000, "single-request latency budget"


def test_an_ordinary_cold_transfer_is_approved():
    # A small transfer between accounts with no history: nothing suspicious, and the
    # online store returns zeros, which the model reads as a genuinely quiet account.
    result = _decide(_tx("10", "RETAIL_01", "20", "SHOP_42", 240.0))
    assert result["decision"] == "APPROVE", result


def test_a_money_mule_transfer_is_not_approved():
    """
    The sender is spraying money across banks and the receiver is a fan-in point, both
    within the hour — the state seeded above. The platform reads that from Redis on its
    own and must not wave the transfer through.

    Under the old policy it did: the rules screamed 1.0, contributed a capped 0.2 to a
    blended score, and 0.2 sat below the 0.23 REVIEW line. The mule was APPROVED.
    """
    result = _decide(_tx(*MULE_SENDER, *MULE_RECEIVER, 175_000.0))
    assert result["decision"] in {"REVIEW", "BLOCK"}, result
    assert result["scores"]["rule_score"] >= 0.8, result


def test_the_mule_scores_higher_than_the_ordinary_transfer():
    """
    The queue's ORDER is the product. An analyst works it top-down and stops when the day
    ends, so a mule below a corner shop is a mule that never gets looked at.

    Which score to assert on is not a detail — it is the whole lesson of this file:

      * `risk_score` and `model_risk` RANK. They come off the margin, which is unbounded
        and never ties, so they can order any two transactions the model can tell apart.
      * `model_score` is the calibrated probability. Isotonic is a STEP function: it is
        monotone but NOT strictly so, by construction. This test used to demand `>` from
        it and failed honestly — both transactions landed on the same step (0.00027805),
        because the model separates them by 3e-6 and an 81-step function cannot resolve
        that. The assertion was wrong, not the platform.

    So: strict on the ranking scale, non-strict on the probability. Asking a step function
    to be strictly increasing is asking it to stop being a calibration.
    """
    quiet = _decide(_tx("10", "RETAIL_01", "20", "SHOP_42", 240.0))
    mule = _decide(_tx(*MULE_SENDER, *MULE_RECEIVER, 175_000.0))

    assert mule["risk_score"] > quiet["risk_score"]
    assert mule["scores"]["gbm_margin"] > quiet["scores"]["gbm_margin"]
    assert mule["scores"]["model_risk"] > quiet["scores"]["model_risk"]
    assert mule["scores"]["model_score"] >= quiet["scores"]["model_score"]

    # `model_risk` is the scale the decision is taken on, and it is a percentile — so it is
    # bounded, and it means the same thing whether one model produced it or two.
    for result in (quiet, mule):
        assert 0.0 <= result["scores"]["model_risk"] <= 1.0
