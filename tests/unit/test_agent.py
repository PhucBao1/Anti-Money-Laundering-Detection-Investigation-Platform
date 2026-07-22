"""
The investigation agent as a state machine — and the property that makes it safe to run at all:
the case survives everything the model can do wrong.

The "draft" step is a supervisor over three specialist calls (narrative -> compliance ->
recommendation, see agent.py's module docstring), so each attempt is 3 LLM calls now, not 1 — the
stub below returns a different canned partial answer depending on WHICH specialist's system prompt
it was called with, matched by object identity against agent.NARRATIVE_SYSTEM /
agent.COMPLIANCE_SYSTEM / agent.RECOMMENDATION_SYSTEM.
"""
from datetime import datetime, timezone

import pytest

pytest.importorskip("langgraph")

from libs.schemas.pydantic_models.case import Case         # noqa: E402
from services.case_manager.src import agent                # noqa: E402

SENDER = "0121523_80D1BD2F0"
RECEIVER = "0134266_814167590"
STRANGER = "0999999_8DEADBEEF"


def _case() -> Case:
    return Case.from_audit_event({
        "transaction_id": "t-1", "sender_node": SENDER, "receiver_node": RECEIVER,
        "decision": "REVIEW", "risk_score": 0.997,
        "scores": {"model_score": 0.09, "rule_score": 1.0},
        "rule_hits": [{"rule_id": "SCATTER_10", "typology": "FAN-OUT", "weight": 0.3,
                       "description": "paid 47 distinct counterparties in the last hour",
                       "evidence": {"distinct_receivers_1h": 47}}],
        "top_features": [{"feature": "src_amt_cum", "contribution": 3.7}],
        "feature_snapshot": {}, "timestamp": datetime.now(timezone.utc).isoformat(),
        "event_type": "audit",
    })


@pytest.fixture(autouse=True)
def no_memory(monkeypatch):
    """Memory needs Postgres; the agent's control flow does not. Stub it out."""
    monkeypatch.setattr(agent.memory, "related_cases", lambda *a, **k: [])


GROUNDED = {"priority": 1, "typology": "FAN-OUT", "citations": [],
            "summary": f"{SENDER} fanned out to 47 counterparties",
            "narrative": f"{SENDER} paid 47 distinct counterparties.",
            "recommended_action": "ESCALATE", "reasoning": "high fan-out, model flagged"}


def _run_with(monkeypatch, drafts):
    """
    Drive the agent with a scripted sequence of FULL (merged) draft records — one entry per
    attempt, not per underlying LLM call. Internally split back into the three specialists' own
    slice of fields, so each stubbed `complete_with` call returns only what that specialist would
    have produced, matched by which system prompt it was called with.
    """
    calls = {"n": 0}

    def complete_with(system, _content):
        answer = dict(drafts[min(calls["n"] // 3, len(drafts) - 1)])
        calls["n"] += 1
        if system is agent.NARRATIVE_SYSTEM:
            return {k: answer[k] for k in ("priority", "summary", "narrative")}
        if system is agent.COMPLIANCE_SYSTEM:
            return {k: answer[k] for k in ("typology", "citations") if k in answer}
        if system is agent.RECOMMENDATION_SYSTEM:
            out = {k: answer[k] for k in ("recommended_action", "reasoning")}
            # Overreach test cases smuggle an extra field onto the whole record; it belongs on the
            # recommendation slice, the specialist that produces the decision-adjacent fields.
            if "outcome" in answer:
                out["outcome"] = answer["outcome"]
            return out
        raise AssertionError(f"unrecognised system prompt: {system[:60]!r}")

    monkeypatch.setattr("services.case_manager.src.llm.complete_with", complete_with)
    agent._GRAPH = None                       # rebuild, so a stubbed complete_with is picked up
    return agent.investigate(_case()), calls


def test_a_grounded_draft_is_returned(monkeypatch):
    result, calls = _run_with(monkeypatch, [GROUNDED])
    assert result is not None
    assert result["recommended_action"] == "ESCALATE"
    assert result["grounded"] is True
    assert calls["n"] == 3, "one attempt is three specialist calls (narrative/compliance/recommendation)"


def test_an_invented_account_triggers_a_retry(monkeypatch):
    """First draft names a stranger; second is clean. The agent must retry, not ship the first."""
    invented = {**GROUNDED, "narrative": f"{SENDER} routed funds to {STRANGER}."}
    result, calls = _run_with(monkeypatch, [invented, GROUNDED])

    assert calls["n"] == 6, "two attempts, three specialist calls each"
    assert result is not None
    assert STRANGER not in result["narrative"]


def test_two_inventions_ship_the_case_with_no_writeup(monkeypatch):
    """
    THE property. A model that invents twice will invent a third time. The case ships WITHOUT a
    write-up — still carrying its score, its rules and its ring — and an analyst works it as they
    did before there was an LLM. A write-up that might be inventing is worse than none.
    """
    invented = {**GROUNDED, "narrative": f"funds went to {STRANGER}"}
    result, calls = _run_with(monkeypatch, [invented, invented, invented])

    assert calls["n"] == agent.MAX_DRAFTS * 3, "the retry loop is bounded on ATTEMPTS, not raw calls"
    assert result is None


def test_a_model_that_tries_to_close_the_case_is_refused(monkeypatch):
    """
    `outcome` is the label the next model trains on. A draft that carries one is overreach, and it
    is discarded — the agent does not let a language model write a training label.
    """
    overreach = {**GROUNDED, "outcome": "FALSE_POSITIVE"}
    result, calls = _run_with(monkeypatch, [overreach, overreach])
    assert result is None


def test_an_invented_ACTION_is_refused_and_retried(monkeypatch):
    bad = {**GROUNDED, "recommended_action": "BLOCK_AND_REPORT"}
    result, calls = _run_with(monkeypatch, [bad, GROUNDED])
    assert calls["n"] == 6
    assert result["recommended_action"] == "ESCALATE"


def test_a_dead_model_server_does_not_lose_the_case(monkeypatch):
    def explode(_system, _content):
        raise ConnectionError("ollama is not up")

    monkeypatch.setattr("services.case_manager.src.llm.complete_with", explode)
    agent._GRAPH = None
    assert agent.investigate(_case()) is None      # no exception escapes
