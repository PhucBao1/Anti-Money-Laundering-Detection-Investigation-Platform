"""A manager changes a threshold, another approves, and the next transfer is scored by it.

    make up-core && make e2e
"""
import pytest

from tests.e2e import rule_history
from tests.e2e.platform_client import (CASES_URL, SCORING_URL, call, decide, is_ready, sign_in,
                                       transfer, wait_for)

pytestmark = pytest.mark.skipif(
    not is_ready(SCORING_URL, CASES_URL), reason="platform not up; run `make up-core`")


@pytest.fixture(scope="module", autouse=True)
def history():
    rule_history.add()
    yield
    rule_history.remove()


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
