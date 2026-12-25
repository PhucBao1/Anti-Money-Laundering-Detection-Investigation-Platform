"""An alert: one transfer worth a look, with the evidence that singled it out.

Frozen once written. Alerts about the same customer are worked together as one Case.
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from fincrime_core.contracts.decision import DecisionEvent

# Rules that describe the receiving account. Every other rule describes the sender.
# A ring's closing transfer arrives at the account the money first left.
RECEIVER_TYPOLOGIES = {"GATHER", "CYCLE"}

RING_RULE = "RING_SCAN"


class RuleHitRecord(BaseModel):
    """One rule that fired, and the evidence that fired it. Mirrors rules.RuleHit."""
    rule_id: str
    typology: str
    weight: float
    description: str
    evidence: dict = Field(default_factory=dict)


class FeatureContribution(BaseModel):
    """One SHAP contribution: which feature pushed the score, and which way."""
    feature: str
    contribution: float


def make_alert_id(transaction_id: str, source: str = "scoring") -> str:
    """Derived from the transaction, so a redelivered event maps to the same alert."""
    key = transaction_id if source == "scoring" else f"{source}:{transaction_id}"
    return "alert_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


class Alert(BaseModel):
    alert_id: str
    # scoring: the live scorer. ring_scan: the nightly search over every transfer.
    source: Literal["scoring", "ring_scan"] = "scoring"
    transaction_id: str
    # Set when the alert is stored.
    case_id: Optional[str] = None

    sender_node: str
    receiver_node: str
    # REVIEW or BLOCK. APPROVE only for a transfer drawn by the below-threshold sample.
    decision: str
    risk_score: float                    # queue order; blends model_risk and rule_score
    model_risk: Optional[float] = None   # percentile the decision was taken on
    # Absent when the model never scored the transfer.
    model_score: Optional[float] = None
    rule_score: Optional[float] = None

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
    rules_version: Optional[int] = None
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
                "recv_currency", "payment_format", "rule_hits", "rules_version", "top_features",
                "feature_snapshot", "missing_features"}),
        )

    @classmethod
    def from_ring(cls, ring: dict, detected_at: datetime) -> "Alert":
        """Build an alert about the account a ring starts and ends at, on its closing transfer."""
        first, last = ring["amounts"][0], ring["amounts"][-1]
        opened, closed = (datetime.fromisoformat(ring["times"][i]) for i in (0, -1))
        return cls(
            alert_id=make_alert_id(ring["transfers"][-1], "ring_scan"),
            source="ring_scan",
            transaction_id=ring["transfers"][-1],
            sender_node=ring["accounts"][-2],
            receiver_node=ring["accounts"][-1],
            decision="REVIEW",
            risk_score=ring["score"],
            event_time=closed,
            amount_paid=last,
            pay_currency=ring["currencies"][-1],
            decided_at=detected_at,
            rule_hits=[RuleHitRecord(
                rule_id=RING_RULE, typology="CYCLE", weight=ring["score"],
                description=f"money returned to the account after {ring['hops']} transfers",
                evidence={"hops": ring["hops"], "hours": ring["hours"], "banks": ring["banks"],
                          "returned": ring["returned"], "sent": first,
                          "sent_currency": ring["currencies"][0],
                          "earlier_dealings": ring["earlier_dealings"]})],
            ring={
                "accounts": ring["accounts"], "amounts": ring["amounts"],
                "currencies": ring["currencies"], "times": ring["times"],
                "transfers": ring["transfers"], "hops": ring["hops"],
                "opened": opened.isoformat(), "days": (closed - opened).days,
                "closing_hop": f"{ring['accounts'][-2]} -> {ring['accounts'][-1]}",
            })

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
