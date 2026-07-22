"""
Streaming rules, expressed as AML typologies rather than "big amount".

These are not the model. They exist so that a pattern the model has never seen — a
brand-new account suddenly fanning money out across six banks — still trips an alert.
The model can only recognise what its training data contained; a rule describes a SHAPE
of behaviour, and keeps working on a typology that first appeared last week.

WHY THIS RETURNS EVIDENCE AND NOT A NUMBER
------------------------------------------
It used to return `float`. The caller learned that `rule_score = 1.0` and nothing else —
not which rule fired, not what value tripped it. That threw away the entire reason the
rules exist:

  * An analyst cannot act on "1.0". They can act on "this account paid 47 different
    people across 30 banks in the last hour". One is a number; the other is a case.
  * An LLM asked to draft the case narrative had nothing to write from, so it would have
    had to invent the reasoning — the worst possible failure mode in a compliance record.
  * A regulator asking "why was this transaction blocked" is owed the rule, the
    threshold, and the observed value.

So each rule that fires returns what tripped it. The score is still the sum, capped at
1.0, so the decision layer behaves exactly as before — but now the decision can explain
itself.

Two rules dropped with the Nigerian schema: `distinct_devices >= 5` (no device data in
the AML source) and `historical_fraud_rate >= 0.5` — the latter aggregated the LABEL over
the account's own transactions, i.e. target leakage dressed up as a rule. It fired on
exactly the accounts already known to be fraudulent, and taught the reviewer nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Amounts are USD, the source's dominant currency.
LARGE_HOURLY_VOLUME = 1_000_000.0
BURST_TX_COUNT = 20
NEW_ACCOUNT_LARGE_PAYMENT = 100_000.0


@dataclass(frozen=True)
class RuleHit:
    """One rule that fired, and the evidence that fired it."""

    rule_id: str          # "SCATTER_10"
    typology: str         # the AML pattern this belongs to
    weight: float         # its contribution to the rule score
    description: str      # plain language, for the analyst and the case file
    evidence: dict = field(default_factory=dict)   # observed value vs the threshold

    def as_dict(self) -> dict:
        return {"rule_id": self.rule_id, "typology": self.typology,
                "weight": self.weight, "description": self.description,
                "evidence": self.evidence}


def evaluate_rules(transaction, model_features: dict, velocity_features: dict
                   ) -> tuple[float, list[RuleHit]]:
    """
    Risk in [0, 1], plus the rules that produced it.

    Returns `(score, hits)`. The score is what the decision layer thresholds on; the hits
    are what a human, an LLM, or an auditor reads.
    """
    hits: list[RuleHit] = []

    def hit(rule_id, typology, weight, description, **evidence):
        hits.append(RuleHit(rule_id, typology, weight, description, evidence))

    # SCATTER: one account paying many distinct counterparties within the hour — the
    # spray half of gather-scatter.
    receivers = velocity_features.get("distinct_receivers_1h", 0)
    if receivers >= 10:
        hit("SCATTER_10", "SCATTER", 0.3,
            f"paid {int(receivers)} distinct counterparties in the last hour",
            distinct_receivers_1h=receivers, threshold=10)
    elif receivers >= 5:
        hit("SCATTER_5", "SCATTER", 0.15,
            f"paid {int(receivers)} distinct counterparties in the last hour",
            distinct_receivers_1h=receivers, threshold=5)

    # GATHER: many distinct senders funnelling into this account — a mule filling up.
    senders = velocity_features.get("distinct_senders_1h", 0)
    if senders >= 10:
        hit("GATHER_10", "GATHER", 0.3,
            f"received from {int(senders)} distinct senders in the last hour",
            distinct_senders_1h=senders, threshold=10)

    # LAYERING: nearly every payment crosses an institution boundary, which is what
    # breaks the audit trail.
    cross_ratio = velocity_features.get("cross_bank_ratio_1h", 0.0)
    tx_count = velocity_features.get("tx_count_1h", 0)
    if cross_ratio > 0.8 and tx_count >= 5:
        hit("LAYERING_CROSS_BANK", "LAYERING", 0.2,
            f"{cross_ratio:.0%} of {int(tx_count)} recent transfers crossed banks",
            cross_bank_ratio_1h=cross_ratio, tx_count_1h=tx_count,
            ratio_threshold=0.8, count_threshold=5)

    # Burst of count, and burst of volume.
    if tx_count >= BURST_TX_COUNT:
        hit("BURST_COUNT", "BURST", 0.2,
            f"{int(tx_count)} transfers in the last hour",
            tx_count_1h=tx_count, threshold=BURST_TX_COUNT)

    volume = velocity_features.get("total_amount_1h", 0.0)
    if volume >= LARGE_HOURLY_VOLUME:
        hit("BURST_VOLUME", "BURST", 0.2,
            f"${volume:,.0f} moved in the last hour",
            total_amount_1h=volume, threshold=LARGE_HOURLY_VOLUME)

    # A large payment out of an account that has never sent before. New accounts move
    # small amounts; a fresh account wiring a fortune is worth a look.
    if model_features.get("src_outdeg", 0) == 0 and \
            transaction.amount_paid > NEW_ACCOUNT_LARGE_PAYMENT:
        hit("NEW_ACCOUNT_LARGE", "STRUCTURING", 0.2,
            f"first-ever outgoing transfer, and it is ${transaction.amount_paid:,.0f}",
            src_outdeg=0, amount_paid=transaction.amount_paid,
            threshold=NEW_ACCOUNT_LARGE_PAYMENT)

    # Currency conversion on a self-transfer: moving value between currencies without
    # changing owner is a classic layering step.
    if model_features.get("self_loop", 0) == 1 and model_features.get("same_currency", 1) == 0:
        hit("SELF_LOOP_FX", "LAYERING", 0.2,
            "transfer to self, converting currency",
            self_loop=1, same_currency=0)

    score = min(sum(h.weight for h in hits), 1.0)
    return score, hits
