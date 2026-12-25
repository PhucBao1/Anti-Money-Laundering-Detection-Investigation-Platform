"""
An investigation case: what an analyst opens, works, and closes.

A CASE IS NOT AN AUDIT RECORD
----------------------------
`gold.fraud_audit` already exists, and it is immutable by design: every decision the
platform ever made, exactly as it made it. A regulator asking "what did you do, and why"
reads that.

A case is the other half — the part with a HUMAN in it. It has state (open, investigating,
closed), an owner, and an outcome. It is the object an analyst works, and it is the only
place a NEW FACT enters the system: "we looked, and this one really was laundering."

So the case carries everything needed to reconstruct the decision (the feature snapshot,
the SHAP contributions, the rules that fired and the values that fired them) and
everything needed to act on it (status, assignee, outcome). It is a compliance record and
a training signal in one object.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

from libs.schemas.pydantic_models.decision import DecisionEvent


class CaseStatus(str, Enum):
    OPEN = "open"                      # created by the platform, nobody has looked
    INVESTIGATING = "investigating"    # an analyst has picked it up
    CLOSED = "closed"                  # an analyst has reached a conclusion


class CaseOutcome(str, Enum):
    """
    The analyst's verdict. This IS the label.

    `CONFIRMED` and `FALSE_POSITIVE` are the two that teach the model something. The other
    two are honest about the cases where nobody learned anything, and they must be kept
    distinct: training on an ESCALATED case as if it were confirmed, or on an INCONCLUSIVE
    one as if it were clean, is inventing labels — which is worse than having none.
    """
    CONFIRMED = "confirmed_laundering"
    FALSE_POSITIVE = "false_positive"
    INCONCLUSIVE = "inconclusive"
    ESCALATED = "escalated"            # sent to a SAR filing / law enforcement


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


def make_case_id(transaction_id: str) -> str:
    """
    Deterministic, from the transaction.

    Kafka is at-least-once: the same audit event WILL be redelivered. A uuid4 here would
    open a second case for the same payment every time that happened, and an analyst
    queue with duplicate cases is a queue nobody trusts. Derived from the transaction, a
    redelivery converges on the case that already exists.
    """
    return "case_" + hashlib.sha1(transaction_id.encode("utf-8")).hexdigest()[:16]


class Case(BaseModel):
    """One investigation. Immutable below the line, mutable above it."""

    case_id: str
    transaction_id: str

    # --- what the platform decided, frozen ---------------------------------------
    sender_node: str
    receiver_node: str
    decision: str                        # REVIEW or BLOCK; APPROVE never opens a case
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

    # The reasons. A case without them is a number with a case_id attached: an analyst
    # cannot work it, an LLM cannot narrate it without inventing, and a regulator asking
    # "why was this stopped" gets no answer.
    rule_hits: list[RuleHitRecord] = Field(default_factory=list)
    top_features: list[FeatureContribution] = Field(default_factory=list)
    feature_snapshot: dict = Field(default_factory=dict)

    # THE RING, if this transfer closed one. The only evidence on a case that no model produced.
    #
    # Attached by the case consumer, from the graph, AFTER the decision — never during scoring.
    # A ring is future information at the moment money leaves an account (A->B->C->A does not exist
    # when A pays B), so it cannot be a model feature without leaking. But for the CLOSING hop
    # every other edge is in the past, and asking "is there a path back to me, in the last 7 days"
    # is both answerable and the single most incriminating thing about the transfer.
    #
    # 271x enriched, measured. And the model, at its deployed threshold, catches laundering INSIDE
    # a triangle at 49.5% and outside one at 47.2% — it cannot see the shape at all.
    ring: Optional[dict] = None

    # The LLM write-up: priority, typology, narrative, recommended action. Enrichment, not record —
    # discarded if the model invents, and absent entirely if the model is not deployed. An analyst
    # works the case from the score, the rules and the ring regardless.
    llm_triage: Optional[dict] = None

    decided_at: datetime

    # --- what the humans do with it ------------------------------------------------
    status: CaseStatus = CaseStatus.OPEN
    assignee: Optional[str] = None
    outcome: Optional[CaseOutcome] = None
    outcome_notes: Optional[str] = None

    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    closed_at: Optional[datetime] = None

    @classmethod
    def from_audit_event(cls, event: dict) -> "Case":
        """Build a case from the event the scoring service publishes.

        Raises pydantic.ValidationError when a field is missing: a default would show an
        analyst a zero score that nobody computed.
        """
        decision = DecisionEvent.model_validate(event)
        return cls(
            case_id=make_case_id(decision.transaction_id),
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

    def summary(self) -> str:
        """One line an analyst can triage from, without opening the case."""
        typologies = sorted({hit.typology for hit in self.rule_hits})
        reasons = ", ".join(typologies) if typologies else "model only"
        return (f"{self.case_id}  {self.decision}  risk={self.risk_score:.4f}  "
                f"{self.sender_node} -> {self.receiver_node}  [{reasons}]")