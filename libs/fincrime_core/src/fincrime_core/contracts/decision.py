"""The audit event the scoring service publishes for every decision.

Shared by the producer (model_serving) and the consumer (case_manager), so a field one side
stops sending fails validation instead of reading as zero.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class DecisionScores(BaseModel):
    """Every score behind a decision. `model_risk` is the one it was taken on."""

    model_risk: float                    # percentile of historical risk, 0..1
    model_score: float                   # calibrated probability
    rule_score: float
    gbm_margin: Optional[float] = None
    gbm_risk: Optional[float] = None
    gnn_margin: Optional[float] = None
    gnn_risk: Optional[float] = None


class DecisionEvent(BaseModel):
    transaction_id: str
    event_type: str = "audit"
    decision: str

    sender_node: str
    receiver_node: str
    event_time: datetime                 # when the money moved
    timestamp: datetime                  # when the decision was made
    amount_paid: float
    pay_currency: str
    amount_received: float
    recv_currency: str
    payment_format: str

    risk_score: float                    # queue order; blends model_risk and rule_score
    scores: DecisionScores
    rule_hits: list[dict] = Field(default_factory=list)
    # Which rule set was in force. 0 is the built-in one; absent in events from before versions.
    rules_version: Optional[int] = None
    top_features: list[dict] = Field(default_factory=list)
    feature_snapshot: dict = Field(default_factory=dict)
    # Inputs that could not be read. Their values were zeros, which otherwise look exactly
    # like an account with no history.
    missing_features: list[str] = Field(default_factory=list)

    @field_validator("event_time", "timestamp")
    def naive_times_are_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
