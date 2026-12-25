"""The rule set: a typed document that scoring evaluates and a manager can tune.

A rule is a list of comparisons that must all hold. There are no free expressions, so a stored
rule set can never run code. Managers change numbers and switch rules on or off; which fields a
rule reads and what it says are fixed here.
"""
from __future__ import annotations

import operator
from dataclasses import dataclass, field
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Where the scoring service finds the rules in force.
ACTIVE_KEY = "fraud:rules:active"

# What a rule may read, and the value when it is absent. The first group comes from the model's
# features, the second from the last hour's activity.
FEATURE_FIELDS = {"src_outdeg": 0, "self_loop": 0, "same_currency": 1}
VELOCITY_FIELDS = {"distinct_receivers_1h": 0, "distinct_senders_1h": 0, "tx_count_1h": 0,
                   "cross_bank_ratio_1h": 0.0, "total_amount_1h": 0.0}
FIELDS = (*FEATURE_FIELDS, *VELOCITY_FIELDS, "amount_paid")

_COMPARE = {">=": operator.ge, ">": operator.gt, "==": operator.eq}


@dataclass(frozen=True)
class RuleHit:
    """One rule that fired, and the evidence that fired it."""

    rule_id: str
    typology: str
    weight: float         # its contribution to the rule score
    description: str      # plain language, for the analyst and the case file
    evidence: dict = field(default_factory=dict)   # observed values and thresholds

    def as_dict(self) -> dict:
        return {"rule_id": self.rule_id, "typology": self.typology,
                "weight": self.weight, "description": self.description,
                "evidence": self.evidence}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Condition(Strict):
    field: str
    compare: Literal[">=", ">", "=="]
    value: float
    # The name the threshold has in the evidence. Conditions without one are part of what the
    # rule means and cannot be tuned.
    threshold: Optional[str] = None

    @model_validator(mode="after")
    def _known_field(self):
        if self.field not in FIELDS:
            raise ValueError(f"a rule cannot read {self.field}")
        return self


class Rule(Strict):
    rule_id: str
    typology: str
    weight: float = Field(ge=0, le=1)
    enabled: bool = True
    conditions: tuple[Condition, ...] = Field(min_length=1)
    # Python format fields over the values in `conditions`.
    description: str
    # The suspicious sign in Law 14/2022/QH15 it is closest to. A suggestion for the report.
    basis: Optional[str] = None
    # Does not fire when this earlier rule did.
    unless: Optional[str] = None


class RuleEdit(Strict):
    """What a manager may change in one rule."""

    enabled: Optional[bool] = None
    weight: Optional[float] = Field(default=None, ge=0, le=1)
    thresholds: dict[str, float] = Field(default_factory=dict)   # by field


class Edits(Strict):
    alert_at: Optional[float] = Field(default=None, gt=0, le=1)
    rules: dict[str, RuleEdit] = Field(default_factory=dict)


class RuleSet(Strict):
    # A transfer whose rules add up to this goes to review whatever the model says.
    alert_at: float = Field(gt=0, le=1)
    rules: tuple[Rule, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self):
        seen: set[str] = set()
        for rule in self.rules:
            if rule.rule_id in seen:
                raise ValueError(f"{rule.rule_id} appears twice")
            if rule.unless and rule.unless not in seen:
                raise ValueError(f"{rule.rule_id} refers to {rule.unless}, which must come first")
            seen.add(rule.rule_id)
        return self

    def evaluate(self, transaction, features: dict, velocity: dict) -> tuple[float, list[RuleHit]]:
        """Return the rule score, 0 to 1, and the hits that add up to it."""
        observed = {name: features.get(name, absent) for name, absent in FEATURE_FIELDS.items()}
        observed.update({name: velocity.get(name, absent)
                         for name, absent in VELOCITY_FIELDS.items()})
        observed["amount_paid"] = transaction.amount_paid
        hits: list[RuleHit] = []
        fired: set[str] = set()
        for rule in self.rules:
            if not rule.enabled or rule.unless in fired:
                continue
            if not all(_COMPARE[c.compare](observed[c.field], c.value) for c in rule.conditions):
                continue
            values = {c.field: observed[c.field] for c in rule.conditions}
            thresholds = {c.threshold: c.value for c in rule.conditions if c.threshold}
            fired.add(rule.rule_id)
            hits.append(RuleHit(rule.rule_id, rule.typology, rule.weight,
                                rule.description.format(**values), {**values, **thresholds}))
        return min(sum(hit.weight for hit in hits), 1.0), hits

    def edited(self, edits: Edits) -> "RuleSet":
        """Return a copy with the numbers changed. Raises ValueError for anything not tunable."""
        known = {rule.rule_id: rule for rule in self.rules}
        for rule_id, edit in edits.rules.items():
            if rule_id not in known:
                raise ValueError(f"no rule {rule_id}")
            tunable = {c.field for c in known[rule_id].conditions if c.threshold}
            if unknown := set(edit.thresholds) - tunable:
                raise ValueError(f"{rule_id} has no threshold on {', '.join(sorted(unknown))}")
            if any(value < 0 for value in edit.thresholds.values()):
                raise ValueError(f"{rule_id}: a threshold cannot be negative")

        def apply(rule: Rule) -> dict:
            document = rule.model_dump()
            edit = edits.rules.get(rule.rule_id)
            if edit is None:
                return document
            if edit.enabled is not None:
                document["enabled"] = edit.enabled
            if edit.weight is not None:
                document["weight"] = edit.weight
            for condition in document["conditions"]:
                condition["value"] = edit.thresholds.get(condition["field"], condition["value"])
            return document

        return RuleSet.model_validate({
            "alert_at": self.alert_at if edits.alert_at is None else edits.alert_at,
            "rules": [apply(rule) for rule in self.rules]})


class PublishedRules(Strict):
    """The rules in force and the version that decisions record."""

    version: int
    rules: RuleSet


def _rule(rule_id, typology, weight, description, *conditions, **more) -> Rule:
    return Rule(rule_id=rule_id, typology=typology, weight=weight, description=description,
                conditions=[Condition(field=f, compare=c, value=v, threshold=t)
                            for f, c, v, t in conditions], **more)


# Version 1, and what scoring falls back on before it has ever read a published version.
# Amount thresholds are compared in the transfer's own currency, as the features are.
BUILT_IN = RuleSet(alert_at=0.80, rules=[
    _rule("SCATTER_10", "SCATTER", 0.3,
          "paid {distinct_receivers_1h:.0f} distinct counterparties in the last hour",
          ("distinct_receivers_1h", ">=", 10, "threshold"), basis="28.2"),
    _rule("SCATTER_5", "SCATTER", 0.15,
          "paid {distinct_receivers_1h:.0f} distinct counterparties in the last hour",
          ("distinct_receivers_1h", ">=", 5, "threshold"), basis="28.2", unless="SCATTER_10"),
    # A mule filling up.
    _rule("GATHER_10", "GATHER", 0.3,
          "received from {distinct_senders_1h:.0f} distinct senders in the last hour",
          ("distinct_senders_1h", ">=", 10, "threshold"), basis="28.2"),
    # Crossing an institution boundary breaks the audit trail.
    _rule("LAYERING_CROSS_BANK", "LAYERING", 0.2,
          "{cross_bank_ratio_1h:.0%} of {tx_count_1h:.0f} recent transfers crossed banks",
          ("cross_bank_ratio_1h", ">", 0.8, "ratio_threshold"),
          ("tx_count_1h", ">=", 5, "count_threshold"), basis="28.2"),
    _rule("BURST_COUNT", "BURST", 0.2, "{tx_count_1h:.0f} transfers in the last hour",
          ("tx_count_1h", ">=", 20, "threshold"), basis="28.1"),
    _rule("BURST_VOLUME", "BURST", 0.2, "${total_amount_1h:,.0f} moved in the last hour",
          ("total_amount_1h", ">=", 1_000_000, "threshold"), basis="28.1"),
    # New accounts move small amounts.
    _rule("NEW_ACCOUNT_LARGE", "STRUCTURING", 0.2,
          "first-ever outgoing transfer, and it is ${amount_paid:,.0f}",
          ("src_outdeg", "==", 0, None), ("amount_paid", ">", 100_000, "threshold"),
          basis="28.1"),
    # Value changes currency without changing owner.
    _rule("SELF_LOOP_FX", "LAYERING", 0.2, "transfer to self, converting currency",
          ("self_loop", "==", 1, None), ("same_currency", "==", 0, None)),
])
