"""Evidence pack for the write-up, and the check that the write-up stays inside it.

The pack is built deterministically from the case, so the model rephrases facts and never
supplies them. `assert_grounded` finds account ids that are not in the pack.
"""
from __future__ import annotations

from libs.schemas.pydantic_models.case import Case


def evidence_pack(case: Case, history: dict | None = None) -> dict:
    """Return every provable fact about the case in one structure.

    This is the only case data the model sees: no raw features and no database handle.
    """
    pack: dict = {
        "case_id": case.case_id,
        "decision": case.decision,
        "transaction": {
            "id": case.transaction_id,
            "from": case.sender_node,
            "to": case.receiver_node,
            "at": (case.event_time or case.decided_at).isoformat(),
            **{name: value for name, value in (
                ("amount_paid", case.amount_paid), ("pay_currency", case.pay_currency),
                ("amount_received", case.amount_received), ("recv_currency", case.recv_currency),
                ("payment_format", case.payment_format)) if value is not None},
        },
        "model": {
            # The raw probability is tiny even for risky cases, so the percentile comes first.
            "risk_percentile": round(
                case.risk_score if case.model_risk is None else case.model_risk, 6),
            "calibrated_probability": round(case.model_score, 6),
        },
        # Include the observed values: analysts and regulators need the reason, not only the score.
        "rules": [
            {"typology": hit.typology, "why": hit.description, "evidence": hit.evidence}
            for hit in case.rule_hits
        ],
        "top_features": [
            {"feature": f.feature, "contribution": f.contribution} for f in case.top_features
        ],
    }

    if case.missing_features:
        pack["not_available_at_decision"] = case.missing_features

    if case.ring:
        # Comes from the graph, not from a model.
        pack["ring"] = {
            "closing_transfer": case.ring["closing_hop"],
            "hops": case.ring["hops"],
            "opened": case.ring["opened"],
            "days_open": case.ring["days"],
            "path": case.ring["accounts"],
            "amounts": case.ring["amounts"],
        }

    if history:
        pack["history"] = {
            "sender_sent": history.get("sent"),
            "sender_distinct_receivers": history.get("distinct_receivers"),
            "receiver_received": history.get("received"),
            "receiver_distinct_senders": history.get("distinct_senders"),
        }

    return pack


def facts(pack: dict) -> set[str]:
    """Return every number and string value in the pack, as strings."""
    found: set[str] = set()

    def walk(value) -> None:
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, (list, tuple)):
            for v in value:
                walk(v)
        elif isinstance(value, bool):
            pass
        elif isinstance(value, (int, float)):
            found.add(f"{value:g}")
            found.add(str(int(value)) if float(value).is_integer() else f"{value}")
        elif isinstance(value, str):
            found.add(value)

    walk(pack)
    return found


def assert_grounded(answer: str, pack: dict) -> list[str]:
    """Return the account ids in the answer that are not in the evidence pack.

    Checks identifiers only. Amounts, dates and claims in the prose are not verified.
    """
    import re

    # Format: "<bank>_<account>", digits then uppercase hex.
    mentioned = set(re.findall(r"\b\d{3,7}_[0-9A-F]{6,12}\b", answer))
    known = facts(pack)
    return sorted(mentioned - known)
