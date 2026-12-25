"""A manager changes a threshold, another approves, and the next transfer is scored by it.

    make up-core && make e2e
"""
from pathlib import Path

import duckdb
import pytest

from tests.e2e.platform_client import (CASES_URL, SCORING_URL, call, decide, is_ready, sign_in,
                                       transfer, wait_for)

pytestmark = pytest.mark.skipif(
    not is_ready(SCORING_URL, CASES_URL), reason="platform not up; run `make up-core`")

HISTORY = Path("data/rule_history/history.parquet")


@pytest.fixture(scope="module", autouse=True)
def history():
    """A few made-up transfers, where nobody has built the real history."""
    if HISTORY.exists():
        yield
        return
    duckdb.execute(f"""COPY (
        SELECT DATE '2022-09-01' AS day, i AS sender, 1 AS src_outdeg, 0 AS self_loop,
               1 AS same_currency, i AS distinct_receivers_1h, 0 AS distinct_senders_1h,
               i AS tx_count_1h, 0.0 AS cross_bank_ratio_1h, 0.0 AS total_amount_1h,
               5.0 AS amount_paid, i % 2 = 0 AS laundering,
               CASE WHEN i % 2 = 0 THEN i END AS chain, 'STACK' AS typology
          FROM range(50) t(i)) TO '{HISTORY}' (FORMAT parquet)""")
    yield
    HISTORY.unlink()


def act(who: str, path: str, **body) -> dict:
    status, answer = call(f"{CASES_URL}/api/v1/rules{path}", body, sign_in(who), timeout=120)
    assert status in (200, 201), answer
    return answer


def change(based_on: int, edits: dict) -> int:
    row = act("thu.manager", "", based_on=based_on)
    path = f"/{row['version']}"
    row = act("thu.manager", f"{path}:edit", revision=row["revision"], edits=edits)
    row = act("thu.manager", f"{path}:simulate", revision=row["revision"])
    row = act("thu.manager", f"{path}:submit", revision=row["revision"], reason="e2e")
    status, answer = call(f"{CASES_URL}/api/v1/rules{path}:approve", {"revision": row["revision"]},
                          sign_in("thu.manager"))
    assert (status, answer["code"]) == (403, "own_rules")
    act("binh.manager", f"{path}:approve", revision=row["revision"])
    return row["version"]


def test_an_approved_change_reaches_the_next_transfer():
    _, versions = call(f"{CASES_URL}/api/v1/rules", headers=sign_in("son.auditor"))
    before, = [v["version"] for v in versions if v["status"] == "active"]
    # A first-ever transfer of 150,000 is reported by a rule at 100,000 and not at 160,000.
    payment = transfer(("66", "RULES_E2E"), ("77", "SHOP"), 150_000.0)
    assert "NEW_ACCOUNT_LARGE" in {h["rule_id"] for h in decide(payment)["rule_hits"]}

    version = change(before, {"rules": {"NEW_ACCOUNT_LARGE": {
        "thresholds": {"amount_paid": 160_000}}}})
    try:
        decision = wait_for(lambda: (lambda d: d if d["rules_version"] == version else None)(
            decide(payment)), timeout=30)
        assert "NEW_ACCOUNT_LARGE" not in {h["rule_id"] for h in decision["rule_hits"]}
    finally:
        # Brought back as a version of its own, since an old one never changes again.
        change(before, {})
