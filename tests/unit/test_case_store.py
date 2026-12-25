"""What the consumer does with an audit event. The SQL is tested in tests/integration."""

import pytest

from fincrime_core.contracts.alert import Alert, make_alert_id
from case_manager.consumer import handle
from tests.factories import decision_event


def audit_event(**overrides) -> dict:
    return decision_event(**{
        "rule_hits": [
            {"rule_id": "SCATTER_10", "typology": "SCATTER", "weight": 0.3,
             "description": "paid 47 distinct counterparties in the last hour",
             "evidence": {"distinct_receivers_1h": 47, "threshold": 10}},
            {"rule_id": "GATHER_10", "typology": "GATHER", "weight": 0.3,
             "description": "received from 52 distinct senders in the last hour",
             "evidence": {"distinct_senders_1h": 52, "threshold": 10}},
        ], **overrides})


def test_the_case_id_is_derived_from_the_transaction():
    """
    Kafka is at-least-once: the same audit event WILL be redelivered. A uuid4 here would
    open a second case for the same payment every time, and an analyst queue with duplicate
    cases is a queue nobody trusts.
    """
    assert make_alert_id("abc") == make_alert_id("abc")
    assert make_alert_id("abc") != make_alert_id("abd")


def test_a_case_carries_the_reasons_and_not_only_the_score():
    """
    `rule_score = 1.0` is not a reason. An analyst cannot work a float, a regulator asking
    "why was this payment stopped" gets no answer from one, and an LLM asked to draft the
    narrative would have to invent the reasoning — the worst failure mode available in a
    compliance record.
    """
    case = Alert.from_audit_event(audit_event())

    assert {h.typology for h in case.rule_hits} == {"SCATTER", "GATHER"}
    scatter = next(h for h in case.rule_hits if h.typology == "SCATTER")
    assert scatter.evidence["distinct_receivers_1h"] == 47
    assert scatter.evidence["threshold"] == 10
    assert "47" in scatter.description

    assert case.top_features[0].feature == "distinct_banks_1h"
    assert case.feature_snapshot["src_outdeg"] == 1400.0


def test_the_summary_reads_as_a_triage_line():
    summary = Alert.from_audit_event(audit_event()).summary()
    assert "REVIEW" in summary
    assert "66_MULE_OUT -> 77_MULE_IN" in summary
    assert "GATHER" in summary and "SCATTER" in summary


@pytest.mark.parametrize("decision", ["REVIEW", "BLOCK"])
def test_review_and_block_open_a_case(monkeypatch, decision):
    opened = []
    monkeypatch.setattr("case_manager.consumer.store.add_alert",
                        lambda case: opened.append(case) or 'case_1')

    assert handle(audit_event(decision=decision)) is True
    assert opened[0].decision == decision


def test_similarity_indexing_happens_after_the_insert_not_before(monkeypatch):
    """
    alert_vectors.alert_id has a foreign key on alerts. Indexing an alert before it is
    stored fails that constraint on every single investigation — this was live in
    production code until caught by a real Postgres round-trip, because semantic.index()'s
    own try/except swallows the FK violation silently. The order, not just that both
    eventually get called, is the thing worth pinning here.
    """
    calls = []
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setattr("case_manager.consumer.store.add_alert",
                        lambda case: calls.append("insert") or "case_1")
    monkeypatch.setattr("case_manager.consumer.investigate",
                        lambda case: {"summary": "test", "citations": []})
    monkeypatch.setattr("case_manager.consumer.semantic.index",
                        lambda case_id, evidence: calls.append("index") or True)

    assert handle(audit_event(decision="BLOCK")) is True
    assert calls == ["insert", "index"]


def test_a_redelivery_does_not_re_index(monkeypatch):
    """add_alert() returns None: a redelivered event must not spend
    an embedding call re-indexing evidence that is already in alert_vectors."""
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setattr("case_manager.consumer.store.add_alert", lambda case: None)
    monkeypatch.setattr("case_manager.consumer.investigate",
                        lambda case: {"summary": "test", "citations": []})
    monkeypatch.setattr(
        "case_manager.consumer.semantic.index",
        lambda case_id, evidence: pytest.fail("a redelivery must not re-index"))

    assert handle(audit_event(decision="BLOCK")) is False


def test_an_approval_does_not_open_a_case(monkeypatch):
    """
    31.9M approvals. Opening a case for each would bury the 79 that matter under the ones
    that do not — the opposite of the job. They are still AUDITED: gold.fraud_audit keeps
    every one, which is what makes an approval-that-was-laundering replayable later.
    """
    monkeypatch.setattr("case_manager.consumer.store.add_alert",
                        lambda case: pytest.fail("an approval must not open a case"))
    monkeypatch.setattr("case_manager.consumer.sampling.SEED", "")
    assert handle(audit_event(decision="APPROVE")) is False


def test_a_shadow_score_is_not_a_decision(monkeypatch):
    monkeypatch.setattr("case_manager.consumer.store.add_alert",
                        lambda case: pytest.fail("a shadow score must not open a case"))
    assert handle(audit_event(event_type="shadow")) is False


def test_an_approval_is_offered_to_the_sample_and_never_opens_a_case(monkeypatch):
    offered = []
    monkeypatch.setattr("case_manager.consumer.sampling.SEED", "seed")
    monkeypatch.setattr("case_manager.consumer.sampling.consider", offered.append)
    assert handle(audit_event(decision="APPROVE")) is False
    assert offered[0].decision == "APPROVE"

    assert handle({"event_type": "audit", "decision": "APPROVE"}) is False, "logged, not fatal"


def test_housekeeping_failures_do_not_stop_the_consumer(monkeypatch):
    from case_manager import consumer

    now, ran = [0.0], []

    def wake_snoozed():
        raise RuntimeError("database is restarting")

    def run_due():
        ran.append(now[0])

    monkeypatch.setattr(consumer.workflow, "wake_snoozed", wake_snoozed)
    monkeypatch.setattr(consumer.sampling, "run_due", run_due)
    housekeeping = consumer.Housekeeping(clock=lambda: now[0])
    for now[0] in (0.0, 1.0, 59.0, 61.0):
        housekeeping.run_if_due()
    assert ran == [0.0, 61.0]
