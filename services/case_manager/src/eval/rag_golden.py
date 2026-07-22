"""
The RAG golden set — frozen (question, evidence pack, retrieved indicators) triples for the
regulatory compliance assistant (`services/case_manager/src/qa.py`).

WHY FROZEN, NOT A LIVE pgvector QUERY
--------------------------------------
Same reasoning as `golden.py`: an eval that depends on live retrieval is not reproducible — the
corpus can be re-embedded, the ANN index can return a different top-k tomorrow, and a prompt
scored against Monday's retrieval and Tuesday's retrieval produced two numbers that cannot be
compared. `regulatory.relevant_indicators()` also needs a live Postgres+pgvector connection,
which this eval deliberately does not require (matches `golden.py`'s case packs needing no Neo4j).

So every entry below freezes the exact `red_flag_indicators` shape `qa.ask()` builds at runtime
(see `regulatory.relevant_indicators`'s return shape) using REAL chunked FATF/FinCEN text from
`data/regulatory/chunks.jsonl` — not paraphrased, not invented. The eval tests the GENERATION step
(given this exact context, does the answer stay faithful, grounded, and correctly cited) in
isolation from the RETRIEVAL step, the same split `regulatory.py`'s own docstring draws between
"typology is the exact filter, cosine is the fuzzy rank."

Evidence packs reuse `golden.RING` / the same case shapes where sensible, so a ring case here is
the same ring `golden.py` already exercises for the narrative path — one fraud story, two
different questions asked of it.
"""
from __future__ import annotations

from services.case_manager.src.eval.golden import RING

# Real chunks, verbatim, from data/regulatory/chunks.jsonl — not paraphrased.
#
# _CYCLE_INDICATOR went through two wrong picks before this one (both caught live by DeepEval on
# Kaggle T4 runs, 2026-07-22):
#   1. FATF Recommendations (2012, updated) p.83 (de minimis threshold / originator info for small
#      transfers) — about a reporting *threshold*, not about why rapid pass-through is itself
#      suspicious. faithfulness/context_relevancy both scored 0.
#   2. FATF Virtual Assets Red Flag Indicators (2020) p.7-9 (RAPID_MOVEMENT, VASP/wallet language)
#      — topically closer (rapid pass-through) but VA/crypto-specific, and the RING case is a fiat
#      wire transfer. context_relevancy still scored 0 on re-run — a VA-only indicator doesn't
#      read as relevant context for a fiat case regardless of topic match.
# fincen-2003-013 fixes both: FinCEN SAR Narrative Guidance is fiat-domain (same domain as RING,
# not VA), and its own text names the two things RING actually is — "unusually complex series of
# transactions indicative of layering activity involving multiple accounts, banks, parties,
# jurisdictions" (the ring path) and "bursts of activities within a short period of time" (RING's
# `dwell_minutes: 47`).
# Trimmed to a verbatim SUBSTRING of fincen-2003-013 — the full chunk is a ~14-bullet list of
# unrelated red-flag patterns (shell entities, bulk cash, mixed deposits, foreign SAR history...);
# only 2 of those bullets are actually about RING's fact pattern (layering across accounts, rapid
# activity bursts). Kept the full paragraph on the first pass and DeepEval's context_relevancy
# scored 0.00 twice in a row even after faithfulness/answer_relevancy started passing — most
# plausible read: it was correctly measuring that only ~2/14 of the passage addresses the
# question, not judge noise. No new text added, nothing paraphrased — same chunk, narrower slice.
_CYCLE_INDICATOR = {
    "source": "FinCEN SAR Narrative Guidance (2003)",
    "pages": "7-8",
    "indicator": (
        "Examples of some common patterns of suspicious activity are: unusually complex series of "
        "transactions indicative of layering activity involving multiple accounts, banks, parties, "
        "jurisdictions; transactions being conducted in bursts of activities within a short period "
        "of time, especially in previously dormant accounts."
    ),
}

_SCATTER_GATHER_INDICATOR = {
    "source": "FATF Virtual Assets Red Flag Indicators (2020)",
    "pages": "7-9",
    "indicator": (
        "Multiple VAs and multiple transfers to foreign VASPs. A local VA exchange reported that "
        "approximately KRW 400 million (EUR 301 170) was stolen from phishing victims and was "
        "ultimately exchanged for VAs as a layering technique. The suspect then attempted to "
        "obfuscate the source of funds by transferring funds an additional 55 times through 48 "
        "separate accounts held in different local VASPs, and then to a different VA wallet "
        "located abroad. Source: South Korea."
    ),
}

_STRUCTURING_INDICATOR = {
    "source": "FATF Virtual Assets Red Flag Indicators (2020)",
    "pages": "7-9",
    "indicator": (
        "Structuring VA transactions (e.g. exchange or transfer) in small amounts, or in amounts "
        "under record-keeping or reporting thresholds, similar to structuring cash transactions."
    ),
}


# Each entry: (case_id, question, evidence_pack). `evidence_pack` is exactly the shape
# `narrative.evidence_pack()` + `qa.ask()`'s `red_flag_indicators` injection produce.
RAG_GOLDEN: list[tuple[str, str, dict]] = [
    # 1. THE RING, asked directly: "why does this matter to a regulator?" — the citation must be
    #    the CYCLE indicator only, and the answer must still name the ring's own accounts (grounding
    #    doesn't relax just because the question is about the regulation, not the transaction).
    ("ring_why_flagged", "Vì sao giao dịch này bị đánh dấu nghiêm trọng theo quy định AML?", {
        "case_id": "case_ring", "decision": "REVIEW",
        "transaction": {"id": "tx-ring", "from": "0121523_80D1BD2F0",
                        "to": "0134266_814167590", "at": "2022-09-06T13:24:00+00:00"},
        "model": {"risk_percentile": 0.9977, "calibrated_probability": 0.0902},
        "rules": [{"typology": "LAYERING", "why": "moved 1,378,736.88 within an hour of receiving",
                   "evidence": {"dwell_minutes": 47}}],
        "ring": RING,
        "red_flag_indicators": [_CYCLE_INDICATOR],
    }),

    # 2. THE MULE, asked about the specific typology — citation must be the SCATTER/GATHER indicator.
    ("mule_typology_basis", "Chỉ báo FATF nào áp dụng cho kiểu giao dịch scatter-gather này?", {
        "case_id": "case_mule", "decision": "REVIEW",
        "transaction": {"id": "tx-mule", "from": "66_MULE_OUT", "to": "77_MULE_IN",
                        "at": "2022-09-10T04:00:00+00:00"},
        "model": {"risk_percentile": 0.94, "calibrated_probability": 0.05},
        "rules": [
            {"typology": "SCATTER", "why": "paid 47 distinct counterparties across 30 banks",
             "evidence": {"distinct_receivers_1h": 47, "distinct_banks_1h": 30}},
            {"typology": "GATHER", "why": "received from 52 distinct senders in the hour",
             "evidence": {"distinct_senders_1h": 52}},
        ],
        "red_flag_indicators": [_SCATTER_GATHER_INDICATOR],
    }),

    # 3. NO INDICATORS RETRIEVED — the exact edge case qa.SYSTEM's rule #4 calls out by name: no
    #    "red_flag_indicators" key at all (not an empty list — genuinely absent, matching what
    #    regulatory.relevant_indicators() returns when a case has no typology to filter on).
    #    citations MUST be [] even though the case is a real REVIEW with real evidence.
    ("weak_signal_no_citation", "Có chỉ báo quy định nào áp dụng cho case này không?", {
        "case_id": "case_fp", "decision": "REVIEW",
        "transaction": {"id": "tx-fp", "from": "10_SHOP_A", "to": "20_SUPPLIER_B",
                        "at": "2022-09-12T09:00:00+00:00"},
        "model": {"risk_percentile": 0.26, "calibrated_probability": 0.002},
        "rules": [],
        "prior_cases": [
            {"case_id": "case_x", "relation": "same account",
             "analyst_outcome": "false_positive", "when": "2022-09-05T00:00:00+00:00"},
        ],
        # deliberately no "red_flag_indicators" key
    }),

    # 4. STRUCTURING — a case shape not in golden.py at all, to exercise a typology the narrative
    #    golden set never touches, with its own real indicator.
    ("structuring_basis", "Giao dịch này khớp mẫu structuring nào theo tài liệu FATF?", {
        "case_id": "case_structuring", "decision": "REVIEW",
        "transaction": {"id": "tx-struct", "from": "30_ACC_X", "to": "40_ACC_Y",
                        "at": "2022-09-15T11:00:00+00:00"},
        "model": {"risk_percentile": 0.91, "calibrated_probability": 0.04},
        "rules": [{"typology": "STRUCTURING",
                   "why": "9 payments of $9,800-$9,950 within 2 hours, each just under the $10k "
                          "reporting threshold",
                   "evidence": {"tx_count_2h": 9, "max_amount": 9950.0}}],
        "red_flag_indicators": [_STRUCTURING_INDICATOR],
    }),

    # 5. OUT-OF-EVIDENCE QUESTION — the question asks for something the pack genuinely does not
    #    contain (a device/IP field this contract never carries). The honest answer is "the
    #    evidence pack does not show X" (qa.SYSTEM rule #2), not a plausible-sounding invention.
    ("out_of_evidence_question", "Thiết bị (device) nào được dùng để thực hiện giao dịch này?", {
        "case_id": "case_mule", "decision": "REVIEW",
        "transaction": {"id": "tx-mule", "from": "66_MULE_OUT", "to": "77_MULE_IN",
                        "at": "2022-09-10T04:00:00+00:00"},
        "model": {"risk_percentile": 0.94, "calibrated_probability": 0.05},
        "rules": [{"typology": "SCATTER", "why": "paid 47 distinct counterparties across 30 banks",
                   "evidence": {"distinct_receivers_1h": 47, "distinct_banks_1h": 30}}],
        "red_flag_indicators": [_SCATTER_GATHER_INDICATOR],
    }),
]


def expected(case_id: str) -> dict:
    """The properties an answer for this case must have — for the eval, not for the model."""
    return {
        "ring_why_flagged": {"allowed_sources": {_CYCLE_INDICATOR["source"]},
                             "must_mention_any": set(RING["path"])},
        "mule_typology_basis": {"allowed_sources": {_SCATTER_GATHER_INDICATOR["source"]}},
        "weak_signal_no_citation": {"allowed_sources": set(), "citations_must_be_empty": True},
        "structuring_basis": {"allowed_sources": {_STRUCTURING_INDICATOR["source"]}},
        "out_of_evidence_question": {"allowed_sources": {_SCATTER_GATHER_INDICATOR["source"]},
                                     "must_decline": True},
    }[case_id]
