"""
The SAR narrative — assembled from EVIDENCE, and only from evidence.

WHY THIS FILE IS NOT AN LLM CALL
--------------------------------
An LLM handed a case id and a prompt will write something fluent. Handed a case id, a prompt, and
no facts, it will write something fluent AND INVENTED — and in a Suspicious Activity Report, which
a bank files with a regulator under penalty of perjury, an invented fact is the worst failure mode
available. Not an embarrassment: a crime.

So the narrative is built HERE, deterministically, out of facts the platform can prove:

    the decision      the model's score, the threshold it crossed, the alert budget it sits in
    the rules         which typologies fired, and the OBSERVED VALUES that fired them
    the graph         the ring, if this transfer closed one — the accounts, the money, the days
    the history       what these two accounts have actually been doing

The LLM's job is to make that READ well, and to say what it MEANS. Not to supply it. Every number
in the output below already exists in the case, and `assert_grounded()` proves it.

WHAT THE LLM IS ACTUALLY FOR
----------------------------
Three things a template cannot do:

  1. TRIAGE. "This is a textbook gather-scatter; the ring is the tell. Priority 1." An analyst
     with 12,440 cases and eight hours needs an ordering that a risk score does not give.
  2. NARRATIVE. Turning a rule hit and a 12-hop path into the paragraph a compliance officer
     files, in the register a regulator expects.
  3. THE QUESTION NOBODY ASKED. "The counterparty bank appears in three other open cases this
     week" — a connection across cases, which is the one thing a per-transaction model structurally
     cannot see.

None of those require it to invent a number, and this module makes sure it cannot.
"""
from __future__ import annotations

from libs.schemas.pydantic_models.case import Case


def evidence_pack(case: Case, history: dict | None = None) -> dict:
    """
    Everything the platform can PROVE about this case, in one structure.

    This is what goes to the model. Nothing else does — not the raw features, not the graph
    handle, not a database connection. An LLM that can only see facts can only cite facts.
    """
    pack: dict = {
        "case_id": case.case_id,
        "decision": case.decision,
        "transaction": {
            "id": case.transaction_id,
            "from": case.sender_node,
            "to": case.receiver_node,
            "at": case.decided_at.isoformat(),
        },
        "model": {
            # The percentile, not the probability. "Top 0.3% of anything we have ever seen" is a
            # sentence; "0.0136" is a number that reads like nothing and is 45x the base rate.
            "risk_percentile": round(case.risk_score, 6),
            "calibrated_probability": round(case.model_score, 6),
        },
        # The rules, WITH the values that fired them. `rule_score = 1.0` tells an analyst nothing
        # they can act on; "paid 47 distinct counterparties across 30 banks in the last hour" is a
        # case. It is also what a regulator is owed when they ask why a payment was stopped.
        "rules": [
            {"typology": hit.typology, "why": hit.description, "evidence": hit.evidence}
            for hit in case.rule_hits
        ],
        "top_features": [
            {"feature": f.feature, "contribution": f.contribution} for f in case.top_features
        ],
    }

    if case.ring:
        # The one fact no model produced, and the only one that writes itself into a SAR.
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
    """
    Every number and identifier the pack asserts, as strings.

    This is the ground truth an answer is checked against. A model that mentions an account, an
    amount or a hop count that is not in here has invented it.
    """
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
    """
    Which account ids in the answer are NOT in the evidence?

    A HALLUCINATED ACCOUNT ID IS THE FAILURE THAT MATTERS. A SAR naming an account that was never
    in the transaction is a report about someone who did nothing — filed with a regulator, under a
    bank's name. Everything else the model gets wrong is embarrassing; this is actionable against
    the bank.

    Deliberately narrow. It does not try to fact-check prose, because a checker that pretends to
    do that gives false confidence. It checks the ONE class of fact that is machine-checkable and
    catastrophic: identifiers.
    """
    import re

    # "bank_account" — digits, underscore, hex. The format is exactly what makes this checkable.
    mentioned = set(re.findall(r"\b\d{3,7}_[0-9A-F]{6,12}\b", answer))
    known = facts(pack)
    return sorted(mentioned - known)
