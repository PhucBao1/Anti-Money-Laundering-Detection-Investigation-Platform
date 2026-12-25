"""Builders for the events services exchange, validated against the shared contract."""
from datetime import datetime, timezone

from libs.schemas.pydantic_models.decision import DecisionEvent


def decision_event(**overrides) -> dict:
    """An audit event as it appears on Kafka. Nested `scores` are merged, not replaced."""
    scores = {"model_risk": 0.997, "model_score": 0.0136, "rule_score": 1.0,
              **overrides.pop("scores", {})}
    event = {
        "transaction_id": "6351ee6ec0896884aa8277c1f64706b4",
        "decision": "REVIEW",
        "sender_node": "66_MULE_OUT",
        "receiver_node": "77_MULE_IN",
        "event_time": "2022-09-06T13:24:00Z",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "amount_paid": 9500.0,
        "pay_currency": "Euro",
        "amount_received": 10200.0,
        "recv_currency": "US Dollar",
        "payment_format": "wire",
        "risk_score": 0.2227,
        "scores": scores,
        "rule_hits": [
            {"rule_id": "SCATTER_10", "typology": "SCATTER", "weight": 0.3,
             "description": "paid 47 distinct counterparties in the last hour",
             "evidence": {"distinct_receivers_1h": 47, "threshold": 10}},
        ],
        "top_features": [{"feature": "distinct_banks_1h", "contribution": 3.69}],
        "feature_snapshot": {"src_outdeg": 1400.0},
        **overrides,
    }
    return DecisionEvent.model_validate(event).model_dump(mode="json")
