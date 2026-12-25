"""An alert: one transfer the scorer flagged, with the evidence behind the decision.

Frozen once written. Alerts about the same customer are worked together as one Case.
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from fincrime_core.contracts.decision import DecisionEvent

# Rules that describe the receiving account. Every other rule describes the sender.
RECEIVER_TYPOLOGIES = {"GATHER"}


class RuleHitRecord(BaseModel):
    """One rule that fired, and the evidence that fired it. Mirrors rules_engine.RuleHit."""
    rule_id: str
    typology: str
    weight: float
    description: str
    evidence: dict = Field(default_factory=dict)


class FeatureContribution(BaseModel):
    """One SHAP contribution: which feature pushed the score, and which way."""
    feature: str
    contribution: float


def make_alert_id(transaction_id: str) -> str:
    """Derived from the transaction, so a redelivered Kafka event maps to the same alert."""
    return "alert_" + hashlib.sha1(transaction_id.encode("utf-8")).hexdigest()[:16]


class Alert(BaseModel):
    alert_id: str
    transaction_id: str
    # Set when the alert is stored.
    case_id: Optional[str] = None

    sender_node: str
    receiver_node: str
    # REVIEW or BLOCK. APPROVE only for a transfer drawn by the below-threshold sample.
    decision: str
    risk_score: float                    # queue order; blends model_risk and rule_score
    model_risk: Optional[float] = None   # percentile the decision was taken on
    model_score: float
    rule_score: float

    # The transfer itself, in its original currency.
    event_time: Optional[datetime] = None
    amount_paid: Optional[float] = None
    pay_currency: Optional[str] = None
    amount_received: Optional[float] = None
    recv_currency: Optional[str] = None
    payment_format: Optional[str] = None

    # Inputs scored as zeros because a store was down. A low score with entries here is not
    # evidence of a quiet account.
    missing_features: list[str] = Field(default_factory=list)

    rule_hits: list[RuleHitRecord] = Field(default_factory=list)
    top_features: list[FeatureContribution] = Field(default_factory=list)
    feature_snapshot: dict = Field(default_factory=dict)

    # The ring this transfer closed, read from the graph after the decision. It cannot be a model
    # feature: when the money first left, the ring did not exist yet.
    ring: Optional[dict] = None

    # The LLM write-up. Optional: absent when the model is off or its draft was not grounded.
    llm_triage: Optional[dict] = None

    decided_at: datetime

    @classmethod
    def from_audit_event(cls, event: dict) -> "Alert":
        """Build an alert from the event the scoring service publishes.

        Raises pydantic.ValidationError when a field is missing: a default would show an
        analyst a zero score that nobody computed.
        """
        decision = DecisionEvent.model_validate(event)
        return cls(
            alert_id=make_alert_id(decision.transaction_id),
            decided_at=decision.timestamp,
            model_risk=decision.scores.model_risk,
            model_score=decision.scores.model_score,
            rule_score=decision.scores.rule_score,
            **decision.model_dump(include={
                "transaction_id", "sender_node", "receiver_node", "decision", "risk_score",
                "event_time", "amount_paid", "pay_currency", "amount_received",
                "recv_currency", "payment_format", "rule_hits", "top_features",
                "feature_snapshot", "missing_features"}),
        )

    @property
    def subject_node(self) -> str:
        """The account the evidence points at: the receiver when only receiver rules fired."""
        typologies = {hit.typology for hit in self.rule_hits}
        if typologies and typologies <= RECEIVER_TYPOLOGIES:
            return self.receiver_node
        return self.sender_node

    def summary(self) -> str:
        """One line for the log."""
        reasons = ", ".join(sorted({hit.typology for hit in self.rule_hits})) or "model only"
        return (f"{self.alert_id}  {self.decision}  risk={self.risk_score:.4f}  "
                f"{self.sender_node} -> {self.receiver_node}  [{reasons}]")
