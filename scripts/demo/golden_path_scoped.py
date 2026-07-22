"""
The Golden Path, scoped to the DECISION — no Kafka, no Flink, no serving cluster.

The interesting half of the golden path is not the streaming plumbing (that belongs on a cluster,
and on Azure for the scale demo). It is what happens to ONE flagged payment: it opens a case, the
graph proves it closed a ring, the regulatory tier finds the published red flags it matches, and a
self-hosted model writes a grounded narrative that CITES those flags — or is thrown away if it
invents one.

This script builds one BLOCK decision by hand and runs it through the real `agent.investigate`,
against a real pgvector store and a real self-hosted model. Everything it prints was produced by the
platform, not staged.

    LLM_ENABLED=true \\
    CASES_DSN=postgresql://admin:password@localhost:5432/fraud_cases \\
    LLM_BASE_URL=http://localhost:11434/v1 LLM_MODEL=qwen2.5:3b-instruct \\
    REG_EMBED_MODEL=bge-m3 \\
    python -m scripts.demo.golden_path_scoped
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from libs.schemas.pydantic_models.case import Case, FeatureContribution, RuleHitRecord
from services.case_manager.src import guardrails, regulatory
from services.case_manager.src.agent import investigate
from services.case_manager.src.narrative import evidence_pack


def a_blocked_gather_scatter_with_a_ring() -> Case:
    """
    A textbook laundering case: money gathered from several sources, scattered out again, and the
    path closes back on itself — a ring the per-transaction model could not see, because at the
    moment the money left the first account the ring did not yet exist.
    """
    ring_path = ["0121523_8AF2C1", "0774310_2BE99D", "0559002_C1740A",
                 "0913887_77FE20", "0448156_9930AB", "0121523_8AF2C1"]
    return Case(
        case_id="demo-goldenpath-0001",
        transaction_id="tx-demo-0001",
        sender_node=ring_path[0],
        receiver_node=ring_path[1],
        decision="BLOCK",
        risk_score=0.994,          # the percentile the ranker assigned — high
        model_score=12.6,          # margin, not probability (see margin-not-probability)
        rule_score=0.87,
        rule_hits=[
            RuleHitRecord(rule_id="R-SCATTER-03", typology="SCATTER", weight=0.5,
                          description="funds fanned out to 30+ counterparties within 24h",
                          evidence={"fan_out": 34, "window_hours": 24}),
            RuleHitRecord(rule_id="R-GATHER-01", typology="GATHER", weight=0.4,
                          description="consolidation from 12 sources into one account the day before",
                          evidence={"fan_in": 12, "window_hours": 26}),
            RuleHitRecord(rule_id="R-RAPID-02", typology="RAPID_MOVEMENT", weight=0.3,
                          description="deposited and withdrawn in full the same day",
                          evidence={"hold_minutes": 41}),
        ],
        top_features=[
            FeatureContribution(feature="dst_amt_cum", contribution=0.31),
            FeatureContribution(feature="log_recv", contribution=0.22),
            FeatureContribution(feature="pay_currency_c", contribution=0.14),
        ],
        ring={
            "closing_hop": [ring_path[-2], ring_path[-1]],
            "hops": 5,
            "opened": "2026-07-09T08:14:00Z",
            "days": 5,
            "accounts": ring_path,
            "amounts": [132713.46, 18264.20],
        },
        decided_at=datetime(2026, 7, 14, 13, 41, tzinfo=timezone.utc),
    )


def show_retrieval(case: Case) -> None:
    """The regulatory tier, on its own — what a supervisor would call this, and where it is written."""
    pack = evidence_pack(case)
    print("\n" + "=" * 88)
    print("REGULATORY RETRIEVAL  —  typology filter (exact) then cosine rank (fuzzy)")
    print("=" * 88)
    print("case typologies:", regulatory.case_typologies(pack))
    indicators = regulatory.relevant_indicators(pack, limit=4)
    if not indicators:
        print("  (nothing retrieved — is the corpus loaded and the embedder up?)")
        return
    for i in indicators:
        print(f"\n  • {i['source']}  (p{i['pages']}, {i['typologies']}, sim={i['similarity']})")
        print(f"    {i['text'][:260]}...")


def show_investigation(case: Case) -> None:
    """The whole agent: evidence -> ring -> related -> regulation -> draft -> GROUND-CHECK."""
    print("\n" + "=" * 88)
    print("INVESTIGATION  —  the self-hosted model, grounded and checked")
    print("=" * 88)
    result = investigate(case)
    if result is None:
        print("  no grounded write-up survived the guardrails — the case ships with its evidence.")
        print("  (this is a SUCCESS of the design, not a failure: better no narrative than a wrong one)")
        return
    print(f"  priority           : {result.get('priority')}")
    print(f"  typology           : {result.get('typology')}")
    print(f"  recommended_action : {result.get('recommended_action')}")
    print(f"  grounded           : {result.get('grounded')}  (survived {result.get('attempts')} draft(s))")
    print(f"\n  summary  : {result.get('summary')}")
    print(f"\n  narrative:\n    {result.get('narrative')}")
    print(f"\n  citations: {result.get('citations')}")


def show_guardrail_catches_a_fabricated_citation() -> None:
    """Deterministic proof the citation guardrail works, without needing the model to misbehave."""
    print("\n" + "=" * 88)
    print("GUARDRAIL  —  a fabricated authority is caught (deterministic)")
    print("=" * 88)
    allowed = regulatory.citation_corpus()
    forged = {"narrative": "This matches FATF Recommendation 20 and advisory FIN-2099-A001.",
              "citations": ["FATF Recommendation 20"]}
    invented = guardrails.assert_citations_grounded(forged, allowed)
    print(f"  corpus the write-up may cite : {sorted(allowed) or '(corpus not loaded)'}")
    print("  model tried to cite          : FATF Recommendation 20 + FIN-2099-A001")
    print(f"  guardrail flagged as invented: {invented}")
    print("  -> the draft would be rejected and the failure quoted back on the retry.")


def main() -> None:
    if os.getenv("LLM_ENABLED", "false").lower() != "true":
        print("set LLM_ENABLED=true (and CASES_DSN / LLM_BASE_URL / REG_EMBED_MODEL) — see the docstring")
        return

    case = a_blocked_gather_scatter_with_a_ring()

    print("=" * 88)
    print("THE CASE  —  one BLOCKED payment, as the consumer would open it")
    print("=" * 88)
    print(json.dumps(evidence_pack(case), indent=2, default=str)[:1100] + " ...")

    show_retrieval(case)
    show_investigation(case)
    show_guardrail_catches_a_fabricated_citation()


if __name__ == "__main__":
    main()
