"""Rings from the nightly scan become alerts in the same queue."""
import json

import pytest

from case_manager import rings, store
from fincrime_core.contracts.alert import Alert
from tests.factories import decision_event

RING = {"accounts": ["01_A", "02_B", "03_C", "01_A"], "transfers": ["t1", "t2", "t3"],
        "times": ["2022-09-01T00:00:00+00:00", "2022-09-02T00:00:00+00:00",
                  "2022-09-03T12:00:00+00:00"],
        "amounts": [100.0, 98.0, 97.0], "currencies": ["Euro"] * 3, "hops": 3, "value": 100.0,
        "returned": 0.97, "hours": 60.0, "banks": 3, "earlier_dealings": 0,
        "closed_on": "2022-09-03", "score": 0.8}


@pytest.fixture
def ring_file(tmp_path):
    path = tmp_path / "rings.jsonl"
    path.write_text(json.dumps(RING) + "\n")
    return str(path)


def test_a_ring_opens_a_case_about_the_account_it_returns_to(case_db, sql, ring_file):
    assert rings.load(ring_file) == {"rings": 1, "already_there": 0, "cases": 1}
    assert rings.load(ring_file) == {"rings": 1, "already_there": 1, "cases": 0}
    [(case_id, party)] = sql("SELECT case_id, party_id FROM cases")
    assert party == "account:1_A"
    [alert] = store.alerts_of(case_id)
    assert (alert.source, alert.model_score, alert.sender_node, alert.receiver_node) == (
        "ring_scan", None, "03_C", "01_A")
    assert alert.ring["days"] == 2 and alert.ring["transfers"] == ["t1", "t2", "t3"]


def test_the_scorer_and_the_scan_can_flag_the_same_transfer(case_db, ring_file):
    rings.load(ring_file)
    scored = Alert.from_audit_event(decision_event(transaction_id="t3", sender_node="1_A"))
    case_id = store.add_alert(scored)
    assert {a.source for a in store.alerts_of(case_id)} == {"scoring", "ring_scan"}
    assert store.add_alert(scored) is None
