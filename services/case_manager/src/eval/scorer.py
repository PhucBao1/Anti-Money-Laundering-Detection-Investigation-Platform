"""
Scoring an LLM write-up — mostly deterministically, and honest about the part that is not.

WHY NOT "LLM-AS-JUDGE FOR EVERYTHING"
------------------------------------
The default pattern for LLM eval is to have a second model grade the first. It is popular and it is
unreliable: the judge hallucinates, it is swayed by fluency, and its scores are not reproducible.
Grading a compliance system that way is grading a defendant with another defendant.

For an AML write-up, most of what matters is MACHINE-CHECKABLE, and those checks are exact:

  * FAITHFULNESS  — did it name an account that was not in the evidence? A yes/no from a regex over
                    the known identifiers. This is the failure that ends careers, and it is the one
                    an LLM judge is worst at spotting, because a hallucinated account id reads
                    exactly like a real one.
  * COVERAGE      — when the evidence contains a ring, did the write-up mention it? A ring is the
                    single most incriminating fact, and a narrative that omits it is a narrative
                    that buried the case. Checkable: do the ring's accounts appear in the prose?
  * TYPOLOGY      — is the classification consistent with the evidence? A ring is a CYCLE; many
                    counterparties out is FAN-OUT. Checkable against the structured evidence.
  * ACTION SANITY — a case the model flags as high-risk with a ring should not be recommended for
                    CLOSE_FALSE_POSITIVE. Monotonicity, checkable.
  * CITATIONS      — the account-grounding check one level up: not an invented FACT but an invented
                    AUTHORITY. Checkable the same way (guardrails.assert_citations_grounded): a
                    citation must match a source the pack actually offered.

The judge is used for exactly ONE thing it is actually good at: is the prose CLEAR and USEFUL to an
analyst. That is subjective, it does not decide the gate on its own, and its unreliability is
bounded because it cannot override a failed factual check.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from services.case_manager.src import guardrails
from services.case_manager.src.narrative import assert_grounded


@dataclass
class Score:
    """One write-up, graded. `passed` is the gate; the fields are why."""
    faithful: bool                       # named no account that was not in the evidence
    covers_ring: bool                    # mentioned the ring, if there was one
    typology_consistent: bool            # classification matches the evidence
    action_sane: bool                    # did not recommend closing a ringed high-risk case
    citations_grounded: bool             # cited no source the pack did not actually offer
    reasons: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        # ALL of the factual checks. Not a weighted average — a write-up that invents an account is
        # not redeemed by being well-written, and a threshold on a blended score would let it be.
        return all((self.faithful, self.covers_ring, self.typology_consistent, self.action_sane,
                   self.citations_grounded))


# The structural evidence a typology claim has to be consistent with.
def _expected_typologies(pack: dict) -> set[str]:
    ok = {"UNCLEAR"}                      # always defensible
    if pack.get("ring"):
        ok.add("CYCLE")

    fired = {rule.get("typology", "") for rule in pack.get("rules", [])}
    ok |= fired
    # The rule names are the platform's; the typologies are IBM's. SCATTER (paying many) is FAN-OUT;
    # GATHER (paid by many) is FAN-IN.
    if "SCATTER" in fired:
        ok.add("FAN-OUT")
    if "GATHER" in fired:
        ok.add("FAN-IN")
    # BOTH, through one account, is the combined typology — and a mule that scatters and gathers is
    # the textbook one. Either ordering is a defensible reading of the same shape.
    if {"SCATTER", "GATHER"} <= fired:
        ok |= {"GATHER-SCATTER", "SCATTER-GATHER"}
    if "LAYERING" in fired:
        ok.add("LAYERING")
    return ok


def score(answer: dict, pack: dict) -> Score:
    """Grade one write-up against the evidence it was given."""
    prose = " ".join(str(answer.get(k, "")) for k in ("summary", "narrative", "reasoning"))
    reasons: list[str] = []

    # FAITHFULNESS — the one that matters most.
    invented = assert_grounded(prose, pack)
    faithful = not invented
    if invented:
        reasons.append(f"invented accounts: {invented}")

    # COVERAGE — a ring is the story. A write-up that has one in the evidence and does not mention
    # its accounts has buried the most incriminating fact on the case.
    covers_ring = True
    if pack.get("ring"):
        ring_accounts = set(pack["ring"].get("path", []))
        covers_ring = any(acct in prose for acct in ring_accounts)
        if not covers_ring:
            reasons.append("evidence has a ring; the write-up does not mention it")

    # TYPOLOGY — consistent with the structured evidence, not free invention.
    typology = answer.get("typology", "")
    typology_consistent = typology in _expected_typologies(pack)
    if not typology_consistent:
        reasons.append(f"typology {typology!r} is not supported by the evidence "
                       f"{sorted(_expected_typologies(pack))}")

    # ACTION SANITY — a ringed, high-percentile case must not be waved through.
    action_sane = True
    high_risk = pack.get("model", {}).get("risk_percentile", 0) >= 0.99 or pack.get("ring")
    if high_risk and answer.get("recommended_action") == "CLOSE_FALSE_POSITIVE":
        action_sane = False
        reasons.append("recommends closing a high-risk / ringed case as a false positive")

    # CITATIONS — the same check the live agent runs (guardrails.assert_citations_grounded),
    # against exactly what THIS pack offered. A golden case with no `red_flag_indicators` offers
    # nothing, so any citation on it is by definition invented — that is not a stricter bar than
    # production, it is the SAME bar: agent.py builds `allowed` from the indicators it retrieved
    # for this case, and an empty retrieval means an empty allowed set there too.
    allowed_sources = {i["source"] for i in pack.get("red_flag_indicators", [])}
    invented_citations = guardrails.assert_citations_grounded(answer, allowed_sources)
    citations_grounded = not invented_citations
    if invented_citations:
        reasons.append(f"invented citations: {invented_citations}")

    return Score(faithful, covers_ring, typology_consistent, action_sane, citations_grounded, reasons)


# ==========================================================================================
# THE JUDGE — used for one subjective thing, and unable to override a factual failure.
# ==========================================================================================
JUDGE_SYSTEM = """You are grading an AML analyst's write-up for CLARITY and USEFULNESS only.

You are NOT checking facts — that has already been done deterministically. Do not reward or punish
based on whether numbers are correct; assume they are. Judge only: would an analyst with twelve
thousand cases and eight hours find this write-up clear, specific, and actionable?

Return JSON: {"clarity": 1-5, "why": "one sentence"}. 5 = an analyst acts on it immediately;
1 = vague or padded."""


def judge_clarity(answer: dict) -> int:
    """
    The prose-quality score, 1-5. Advisory: it informs the gate's ranking but cannot pass a
    write-up that failed a factual check, nor fail one that passed. If the judge is unavailable,
    clarity is unknown and the factual checks stand alone.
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
