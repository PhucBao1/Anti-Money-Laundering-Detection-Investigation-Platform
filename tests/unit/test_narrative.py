"""
The LLM may write. It may not invent.

A Suspicious Activity Report is filed with a regulator under a bank's name. An account id in one
that was never in the transaction is not a bad user experience — it is a report accusing someone
who did nothing, and it is actionable against the bank.

So the model sees an EVIDENCE PACK and nothing else: no database, no graph handle, no tool that
can go and look something up. Everything it is allowed to cite is already in front of it, and the
gate checks afterwards that every account it named was there.

These tests pin the EVIDENCE layer: what the model is allowed to see (narrative.evidence_pack)
and the check that every account it names was in that evidence (narrative.assert_grounded). The
agent's control flow — retry, give-up, no-authority — is tested in test_agent.py; the guardrails
in test_guardrails.py.
"""
from datetime import datetime, timezone


from libs.schemas.pydantic_models.case import Case
from services.case_manager.src.narrative import assert_grounded, evidence_pack

SENDER = "0121523_80D1BD2F0"
RECEIVER = "0134266_814167590"
STRANGER = "0999999_8DEADBEEF"          # never in any evidence


def _case(**overrides) -> Case:
    event = {
        "transaction_id": "t-1",
        "sender_node": SENDER,
        "receiver_node": RECEIVER,
        "decision": "REVIEW",
        "risk_score": 0.9977,
        "scores": {"model_score": 0.0902, "rule_score": 1.0},
        "rule_hits": [
            {"rule_id": "SCATTER_10", "typology": "SCATTER", "weight": 0.3,
             "description": "paid 47 distinct counterparties in the last hour",
             "evidence": {"distinct_receivers_1h": 47, "threshold": 10}},
        ],
        "top_features": [{"feature": "src_amt_cum", "contribution": 3.69}],
        "feature_snapshot": {"src_outdeg": 1400.0},
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event_type": "audit",
    }
    case = Case.from_audit_event(event)
    for key, value in overrides.items():
        setattr(case, key, value)
    return case


def test_the_evidence_pack_carries_the_values_that_fired_the_rules():
    """
    `rule_score = 1.0` is not a reason. An analyst cannot work a float, a regulator asking "why
    was this payment stopped" gets no answer from one, and an LLM asked to narrate it would have
    to invent the reasoning — which is the worst failure mode available in a compliance record.
    """
    pack = evidence_pack(_case())

    rule = pack["rules"][0]
    assert rule["typology"] == "SCATTER"
    assert rule["evidence"]["distinct_receivers_1h"] == 47
    assert "47" in rule["why"]


def test_the_ring_is_in_the_pack_when_there_is_one():
    """The one fact no model produced — and the only one that writes itself into a SAR."""
    ring = {"closing_hop": f"{SENDER} -> {RECEIVER}", "hops": 12, "days": 5,
            "opened": "2022-09-01T00:19:00Z",
            "accounts": [SENDER, RECEIVER, "0036925_810E343A0"],
            "amounts": [132713.46, 18264.20]}

    pack = evidence_pack(_case(ring=ring))

    assert pack["ring"]["hops"] == 12
    assert pack["ring"]["days_open"] == 5
    assert SENDER in pack["ring"]["path"]


def test_a_case_with_no_ring_says_nothing_about_rings():
    """Most flagged transfers close no ring. Absence must be absence — not an empty shape the
    model can read as 'a ring was looked for and something was found'."""
    assert "ring" not in evidence_pack(_case())


def test_an_account_in_the_evidence_is_grounded():
    pack = evidence_pack(_case())
    answer = f"{SENDER} paid {RECEIVER} after fanning out to 47 counterparties."
    assert assert_grounded(answer, pack) == []


def test_an_account_that_is_not_in_the_evidence_is_caught():
    """
    THE test. The model writes fluently about an account that was never in the transaction. Nothing
    about the sentence looks wrong; it reads exactly like the true ones.
    """
    pack = evidence_pack(_case())
    answer = f"{SENDER} paid {RECEIVER}, and funds were then routed to {STRANGER}."

    assert assert_grounded(answer, pack) == [STRANGER]
