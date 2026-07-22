"""
The case: where a decision becomes something a human can work, and a fact can come back.

`gold.fraud_audit` already records every decision, immutably. A case is the other half —
the part with a human in it. It has state, an owner, and an OUTCOME, and that outcome is
the only new information this platform ever produces:

  * it is the LABEL the next model trains on. Without it, every retrain relearns the same
    static dataset, and the model never improves at the thing it is actually wrong about —
    the 6,626 false positives an analyst wades through to find 79 real cases.
  * it is the EVAL SET for anything an LLM does here.

These tests are pure: no Postgres. What they pin is the contract — the id derivation that
makes Kafka redelivery safe, and the outcome taxonomy that stops invented labels reaching
the trainer. The store's SQL behaviour is exercised against a real database in
tests/integration.
"""
from datetime import datetime, timezone

import pytest

from libs.schemas.pydantic_models.case import (
    Case, CaseOutcome, CaseStatus, make_case_id)
from services.case_manager.src.consumer import handle


def audit_event(**overrides) -> dict:
    base = {
        "transaction_id": "6351ee6ec0896884aa8277c1f64706b4",
        "sender_node": "66_MULE_OUT",
        "receiver_node": "77_MULE_IN",
        "decision": "REVIEW",
        "risk_score": 0.2227,
        "scores": {"model_score": 0.0136, "rule_score": 1.0},
        "rule_hits": [
            {"rule_id": "SCATTER_10", "typology": "SCATTER", "weight": 0.3,
             "description": "paid 47 distinct counterparties in the last hour",
             "evidence": {"distinct_receivers_1h": 47, "threshold": 10}},
            {"rule_id": "GATHER_10", "typology": "GATHER", "weight": 0.3,
             "description": "received from 52 distinct senders in the last hour",
             "evidence": {"distinct_senders_1h": 52, "threshold": 10}},
        ],
        "top_features": [{"feature": "distinct_banks_1h", "contribution": 3.69}],
        "feature_snapshot": {"src_outdeg": 1400.0},
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event_type": "audit",
    }
    return {**base, **overrides}


def test_the_case_id_is_derived_from_the_transaction():
    """
    Kafka is at-least-once: the same audit event WILL be redelivered. A uuid4 here would
    open a second case for the same payment every time, and an analyst queue with duplicate
    cases is a queue nobody trusts.
    """
    assert make_case_id("abc") == make_case_id("abc")
    assert make_case_id("abc") != make_case_id("abd")


def test_a_case_carries_the_reasons_and_not_only_the_score():
    """
    `rule_score = 1.0` is not a reason. An analyst cannot work a float, a regulator asking
    "why was this payment stopped" gets no answer from one, and an LLM asked to draft the
    narrative would have to invent the reasoning — the worst failure mode available in a
    compliance record.
    """
    case = Case.from_audit_event(audit_event())

    assert {h.typology for h in case.rule_hits} == {"SCATTER", "GATHER"}
    scatter = next(h for h in case.rule_hits if h.typology == "SCATTER")
    assert scatter.evidence["distinct_receivers_1h"] == 47
    assert scatter.evidence["threshold"] == 10
    assert "47" in scatter.description

    assert case.top_features[0].feature == "distinct_banks_1h"
    assert case.feature_snapshot["src_outdeg"] == 1400.0


def test_a_new_case_starts_open_with_no_verdict():
    case = Case.from_audit_event(audit_event())
    assert case.status is CaseStatus.OPEN
    assert case.outcome is None
    assert case.closed_at is None


def test_the_summary_reads_as_a_triage_line():
    summary = Case.from_audit_event(audit_event()).summary()
    assert "REVIEW" in summary
    assert "66_MULE_OUT -> 77_MULE_IN" in summary
    assert "GATHER" in summary and "SCATTER" in summary


@pytest.mark.parametrize("decision", ["REVIEW", "BLOCK"])
def test_review_and_block_open_a_case(monkeypatch, decision):
    opened = []
    monkeypatch.setattr("services.case_manager.src.consumer.store.upsert",
                        lambda case: opened.append(case) or True)

    assert handle(audit_event(decision=decision)) is True
    assert opened[0].decision == decision


def test_similarity_indexing_happens_after_the_upsert_not_before(monkeypatch):
    """
    case_vectors.case_id has a foreign key on cases.case_id. Indexing a case before it is
    store.upsert()'d fails that constraint on every single investigation — this was live in
    production code until caught by a real Postgres round-trip, because semantic.index()'s
    own try/except swallows the FK violation silently. The order, not just that both
    eventually get called, is the thing worth pinning here.
    """
    calls = []
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setattr("services.case_manager.src.consumer.store.upsert",
                        lambda case: calls.append("upsert") or True)
    monkeypatch.setattr("services.case_manager.src.consumer.investigate",
                        lambda case: {"summary": "test", "citations": []})
    monkeypatch.setattr("services.case_manager.src.consumer.semantic.index",
                        lambda case_id, evidence: calls.append("index") or True)

    assert handle(audit_event(decision="BLOCK")) is True
    assert calls == ["upsert", "index"]


def test_a_redelivery_does_not_re_index(monkeypatch):
    """upsert() returns False on ON CONFLICT DO NOTHING — a redelivered event must not spend
    an embedding call re-indexing evidence that is already in case_vectors."""
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setattr("services.case_manager.src.consumer.store.upsert", lambda case: False)
    monkeypatch.setattr("services.case_manager.src.consumer.investigate",
                        lambda case: {"summary": "test", "citations": []})
    monkeypatch.setattr(
        "services.case_manager.src.consumer.semantic.index",
        lambda case_id, evidence: pytest.fail("a redelivery must not re-index"))

    assert handle(audit_event(decision="BLOCK")) is False


def test_an_approval_does_not_open_a_case(monkeypatch):
    """
    31.9M approvals. Opening a case for each would bury the 79 that matter under the ones
    that do not — the opposite of the job. They are still AUDITED: gold.fraud_audit keeps
    every one, which is what makes an approval-that-was-laundering replayable later.
    """
    monkeypatch.setattr("services.case_manager.src.consumer.store.upsert",
                        lambda case: pytest.fail("an approval must not open a case"))
    assert handle(audit_event(decision="APPROVE")) is False


def test_a_shadow_score_is_not_a_decision(monkeypatch):
    monkeypatch.setattr("services.case_manager.src.consumer.store.upsert",
                        lambda case: pytest.fail("a shadow score must not open a case"))
    assert handle(audit_event(event_type="shadow")) is False


def test_the_outcome_taxonomy_separates_what_teaches_from_what_does_not():
    """
    Only CONFIRMED and FALSE_POSITIVE are labels. Training on an ESCALATED case as if it
    were confirmed, or on an INCONCLUSIVE one as if it were clean, is INVENTING labels —
    which is worse than having none, because the model cannot tell the difference.
    """
    import ast
    import inspect

    from services.case_manager.src import store

    teaches = {CaseOutcome.CONFIRMED, CaseOutcome.FALSE_POSITIVE}
    silent = {CaseOutcome.INCONCLUSIVE, CaseOutcome.ESCALATED}

    assert teaches | silent == set(CaseOutcome)
    assert not teaches & silent

    # And the label query must ASK for exactly the two that teach. Read the CODE, not the
    # prose: the docstring names the excluded outcomes precisely in order to explain the
    # exclusion, so it has to come out before we look.
    function = ast.parse(inspect.getsource(store.labelled)).body[0]
    if (function.body and isinstance(function.body[0], ast.Expr)
            and isinstance(function.body[0].value, ast.Constant)):
        function.body = function.body[1:]              # drop the docstring

    code = ast.dump(ast.Module(body=function.body, type_ignores=[]))
    assert "CONFIRMED" in code and "FALSE_POSITIVE" in code
    assert "INCONCLUSIVE" not in code, "an inconclusive case is not a label"
    assert "ESCALATED" not in code, "an escalated case is not yet a verdict"


def test_a_redelivery_must_not_overwrite_a_verdict():
    """
    The insert is ON CONFLICT DO NOTHING, and that is load-bearing. Upserting on conflict
    would let a Kafka redelivery overwrite an analyst's conclusion with the platform's
    original decision — silently discarding the only new information the system produces.
    """
    from pathlib import Path
    source = (Path(__file__).resolve().parents[2] / "services" / "case_manager" /
              "src" / "store.py").read_text()

    insert = source.split("def upsert")[1]
    assert "ON CONFLICT (case_id) DO NOTHING" in insert
    assert "DO UPDATE" not in insert

    closing = source.split("def close")[1]
    # A verdict is not editable: the UPDATE refuses a case that is already closed.
    assert "status <> 'closed'" in closing
