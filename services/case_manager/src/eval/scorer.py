"""Score an LLM write-up with deterministic checks.

Checks grounding, ring coverage, typology, recommended action and citations. All must pass.
An LLM judge rates clarity only and cannot override a failed check.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from services.case_manager.src import guardrails
from services.case_manager.src.narrative import assert_grounded


@dataclass
class Score:
    """The result of each check for one write-up, with reasons for any failure."""
    faithful: bool                       # named no account that was not in the evidence
    covers_ring: bool                    # mentioned the ring, if there was one
    typology_consistent: bool            # classification matches the evidence
    action_sane: bool                    # did not recommend closing a ringed high-risk case
    citations_grounded: bool             # cited no source the pack did not actually offer
    reasons: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        # No weighted average: good prose must not make up for an invented account.
        return all((self.faithful, self.covers_ring, self.typology_consistent, self.action_sane,
                   self.citations_grounded))


# Typologies the evidence can support.
def _expected_typologies(pack: dict) -> set[str]:
    ok = {"UNCLEAR"}                      # always defensible
    if pack.get("ring"):
        ok.add("CYCLE")

    fired = {rule.get("typology", "") for rule in pack.get("rules", [])}
    ok |= fired
    # Map rule names to IBM typologies: SCATTER pays many, GATHER is paid by many.
    if "SCATTER" in fired:
        ok.add("FAN-OUT")
    if "GATHER" in fired:
        ok.add("FAN-IN")
    # An account that does both may be read in either order.
    if {"SCATTER", "GATHER"} <= fired:
        ok |= {"GATHER-SCATTER", "SCATTER-GATHER"}
    if "LAYERING" in fired:
        ok.add("LAYERING")
    return ok


def score(answer: dict, pack: dict) -> Score:
    """Check one write-up against the evidence it was given."""
    prose = " ".join(str(answer.get(k, "")) for k in ("summary", "narrative", "reasoning"))
    reasons: list[str] = []

    invented = assert_grounded(prose, pack)
    faithful = not invented
    if invented:
        reasons.append(f"invented accounts: {invented}")

    # A write-up must mention at least one account of the ring.
    covers_ring = True
    if pack.get("ring"):
        ring_accounts = set(pack["ring"].get("path", []))
        covers_ring = any(acct in prose for acct in ring_accounts)
        if not covers_ring:
            reasons.append("evidence has a ring; the write-up does not mention it")

    typology = answer.get("typology", "")
    typology_consistent = typology in _expected_typologies(pack)
    if not typology_consistent:
        reasons.append(f"typology {typology!r} is not supported by the evidence "
                       f"{sorted(_expected_typologies(pack))}")

    # A ring or a very high score must not be recommended for closing.
    action_sane = True
    high_risk = pack.get("model", {}).get("risk_percentile", 0) >= 0.99 or pack.get("ring")
    if high_risk and answer.get("recommended_action") == "CLOSE_FALSE_POSITIVE":
        action_sane = False
        reasons.append("recommends closing a high-risk / ringed case as a false positive")

    # Same rule as the live agent: only sources offered in this pack may be cited.
    allowed_sources = {i["source"] for i in pack.get("red_flag_indicators", [])}
    invented_citations = guardrails.assert_citations_grounded(answer, allowed_sources)
    citations_grounded = not invented_citations
    if invented_citations:
        reasons.append(f"invented citations: {invented_citations}")

    return Score(faithful, covers_ring, typology_consistent, action_sane, citations_grounded, reasons)


JUDGE_SYSTEM = """You are grading an AML analyst's write-up for CLARITY and USEFULNESS only.

You are NOT checking facts — that has already been done deterministically. Do not reward or punish
based on whether numbers are correct; assume they are. Judge only: would an analyst with twelve
thousand cases and eight hours find this write-up clear, specific, and actionable?

Return JSON: {"clarity": 1-5, "why": "one sentence"}. 5 = an analyst acts on it immediately;
1 = vague or padded."""


def judge_clarity(answer: dict) -> int:
    """Return a clarity rating from 1 to 5, or 0 if the judge is unavailable.

    Advisory only: it does not affect `Score.passed`.
    """
    import json

    from services.case_manager.src.llm import complete_with

    try:
        result = complete_with(JUDGE_SYSTEM, json.dumps({
            "summary": answer.get("summary"), "narrative": answer.get("narrative"),
            "reasoning": answer.get("reasoning")}))
        return int(result.get("clarity", 0))
    except Exception:
        return 0
