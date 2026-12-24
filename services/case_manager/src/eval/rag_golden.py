"""Frozen questions, evidence packs and retrieved indicators for evaluating qa.py.

Retrieval results are fixed so only the generation step is tested, without a database.
Indicator text must be copied verbatim from data/regulatory/chunks.jsonl.
"""
from __future__ import annotations

from services.case_manager.src.eval.golden import RING

# Excerpt of chunk fincen-2003-013. It must describe fiat layering, like RING itself, and stay
# short: unrelated passages lower the DeepEval context relevancy score.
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


# (case_id, question, evidence_pack), in the shape narrative.evidence_pack() returns, plus the
# `red_flag_indicators` that qa.ask() adds.
RAG_GOLDEN: list[tuple[str, str, dict]] = [
    # Asks for the regulatory basis; the answer must still name accounts from the ring.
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

    # Asks which indicator applies; only the scatter-gather source may be cited.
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

    # No `red_flag_indicators` key, as when nothing was retrieved. Citations must be empty.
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
    }),

    # A typology that golden.py does not cover.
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

    # Asks for a device, which the pack never contains. The answer must decline.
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
    """Return the properties an answer for this case must have."""
    return {
        "ring_why_flagged": {"allowed_sources": {_CYCLE_INDICATOR["source"]},
                             "must_mention_any": set(RING["path"])},
        "mule_typology_basis": {"allowed_sources": {_SCATTER_GATHER_INDICATOR["source"]}},
        "weak_signal_no_citation": {"allowed_sources": set(), "citations_must_be_empty": True},
        "structuring_basis": {"allowed_sources": {_STRUCTURING_INDICATOR["source"]}},
        "out_of_evidence_question": {"allowed_sources": {_SCATTER_GATHER_INDICATOR["source"]},
                                     "must_decline": True},
    }[case_id]
