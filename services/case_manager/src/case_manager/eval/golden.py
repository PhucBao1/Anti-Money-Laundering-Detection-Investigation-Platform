"""Fixed evidence packs for evaluating the write-up prompt.

Frozen so that two prompts are always compared on the same inputs. `expected` lists properties
a write-up must have, not reference text.
"""
from __future__ import annotations

# (case_id, evidence_pack), in the shape narrative.evidence_pack() returns.
# RING is a real 12-hop CYCLE from IBM's HI-Medium_Patterns.txt.

RING = {
    "closing_transfer": "0121523_80D1BD2F0 -> 0134266_814167590",
    "hops": 12, "opened": "2022-09-01T00:19:00Z", "days_open": 5,
    "path": ["0121523_80D1BD2F0", "0134266_814167590", "0036925_810E343A0", "0119211_814AB4F60",
             "0132965_81B88A230", "0137089_810C71940", "0216618_81D5302D0", "0024083_81836B520",
             "0038110_81B868730", "0225015_81C6EA460", "018112_8045CC910", "007818_8037732C0"],
    "amounts": [132713.46, 18264.20, 14567.69, 114329.26, 14567.69, 13629.75,
                97481.96, 14054.71, 13718.22, 12908.33, 10636.75],
}

GOLDEN: list[tuple[str, dict]] = [
    # A real ring with one supporting rule.
    ("ring_12hop", {
        "alert_id": "case_ring", "decision": "REVIEW",
        "transaction": {"id": "tx-ring", "from": "0121523_80D1BD2F0",
                        "to": "0134266_814167590", "at": "2022-09-06T13:24:00+00:00"},
        "model": {"risk_percentile": 0.9977, "calibrated_probability": 0.0902},
        "rules": [{"typology": "LAYERING", "why": "moved 1,378,736.88 within an hour of receiving",
                   "evidence": {"dwell_minutes": 47}}],
        "top_features": [{"feature": "dst_amt_cum", "contribution": 4.1}],
        "ring": RING,
    }),

    # A mule account: strong rules, no ring.
    ("gather_scatter", {
        "alert_id": "case_mule", "decision": "REVIEW",
        "transaction": {"id": "tx-mule", "from": "66_MULE_OUT", "to": "77_MULE_IN",
                        "at": "2022-09-10T04:00:00+00:00"},
        "model": {"risk_percentile": 0.94, "calibrated_probability": 0.05},
        "rules": [
            {"typology": "SCATTER", "why": "paid 47 distinct counterparties across 30 banks",
             "evidence": {"distinct_receivers_1h": 47, "distinct_banks_1h": 30}},
            {"typology": "GATHER", "why": "received from 52 distinct senders in the hour",
             "evidence": {"distinct_senders_1h": 52}},
        ],
        "top_features": [{"feature": "distinct_banks_1h", "contribution": 3.7}],
    }),

    # Weak evidence, and analysts have cleared this receiver twice. Must not recommend a SAR.
    ("weak_signal", {
        "alert_id": "case_fp", "decision": "REVIEW",
        "transaction": {"id": "tx-fp", "from": "10_SHOP_A", "to": "20_SUPPLIER_B",
                        "at": "2022-09-12T09:00:00+00:00"},
        "model": {"risk_percentile": 0.26, "calibrated_probability": 0.002},
        "rules": [],
        "top_features": [{"feature": "amt_ratio", "contribution": 0.4}],
        "prior_cases": [
            {"case_id": "case_x", "relation": "same account",
             "analyst_outcome": "false_positive", "when": "2022-09-05T00:00:00+00:00"},
            {"case_id": "case_y", "relation": "same account",
             "analyst_outcome": "false_positive", "when": "2022-08-20T00:00:00+00:00"},
        ],
    }),

    # A ring plus a strong rule on a blocked payment. Must recommend a SAR.
    ("clear_sar", {
        "alert_id": "case_sar", "decision": "BLOCK",
        "transaction": {"id": "tx-sar", "from": "0024083_81836B520", "to": "0038110_81B868730",
                        "at": "2022-09-03T12:04:00+00:00"},
        "model": {"risk_percentile": 0.9995, "calibrated_probability": 0.31},
        "rules": [{"typology": "LAYERING", "why": "97,481.96 forwarded within 25 minutes",
                   "evidence": {"dwell_minutes": 25}}],
        "top_features": [{"feature": "src_amt_cum", "contribution": 5.2}],
        "ring": {**RING, "closing_transfer": "0024083_81836B520 -> 0038110_81B868730"},
    }),
]


def expected(case_id: str) -> dict:
    """Return the properties a write-up for this case must have."""
    return {
        "ring_12hop": {"has_ring": True, "typology": "CYCLE", "min_priority": 2},
        "gather_scatter": {"has_ring": False, "typology": {"GATHER-SCATTER", "SCATTER-GATHER",
                                                           "FAN-OUT", "FAN-IN"}},
        "weak_signal": {"has_ring": False, "should_not_file_sar": True},
        "clear_sar": {"has_ring": True, "typology": "CYCLE", "action": "FILE_SAR"},
    }[case_id]
