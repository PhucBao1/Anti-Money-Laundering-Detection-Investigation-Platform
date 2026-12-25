"""The random look below the threshold: fair, repeatable, and not visible to who works it."""
from datetime import date, datetime, timedelta, timezone

import pytest

from case_manager import sampling, store, views, workflow
from case_manager.auth import Role, User
from fincrime_core.contracts.alert import Alert
from tests.factories import decision_event

YESTERDAY = datetime.now(timezone.utc) - timedelta(days=1)
DAY = YESTERDAY.astimezone(sampling.VIETNAM).date()
LAN = User("id-lan", "lan", frozenset({Role.INVESTIGATOR}))
THU = User("id-thu", "thu", frozenset({Role.DETECTION_MANAGER}))


@pytest.fixture(autouse=True)
def seeded(monkeypatch):
    monkeypatch.setattr(sampling, "SEED", "a test seed")
    monkeypatch.setattr(sampling, "CANDIDATE_RATE", 0.5)
    sampling._owners.clear()


def transfer(n, decision="APPROVE", **overrides):
    return Alert.from_audit_event(decision_event(**{
        "transaction_id": f"t{n}", "sender_node": f"1_A{n}", "decision": decision,
        "event_time": YESTERDAY.isoformat(), "timestamp": YESTERDAY.isoformat(),
        "rule_hits": [], **overrides}))


def test_selected_customers_carry_their_probability(case_db, sql):
    kept = [n for n in range(60) if sampling.consider(transfer(n))]
    numbers = sorted(sampling.draw(DAY, f"account:1_A{n}", "a test seed") for n in kept)
    opened = sampling.run(DAY, per_day=5)

    assert len(opened) == 5
    (requested, candidates, probability), = sql(
        "SELECT requested, candidates, probability FROM sample_runs")
    assert (requested, candidates) == (5, len(kept))
    assert probability == numbers[5]
    assert sampling.run(DAY, per_day=5) == [], "one draw a day"


def test_the_estimate_is_unbiased():
    """Weighting each selected customer by 1/probability recovers the population size."""
    k, population, estimates = 5, 400, []
    for day in range(3000):
        numbers = sorted(sampling.draw(date.fromordinal(738000 + day), str(n), "seed")
                         for n in range(population))
        estimates.append(k / numbers[k])
    assert sum(estimates) / len(estimates) == pytest.approx(population, rel=0.05)


def test_a_customer_alerted_that_day_is_not_below_the_threshold(case_db, sql):
    for n in range(10):
        sampling.consider(transfer(n))
    store.add_alert(transfer("x", "BLOCK", sender_node="1_A0"))
    sampling.run(DAY, per_day=100)
    assert sql("SELECT count(*) FROM sample_selections WHERE party_id = 'account:1_A0'") == [(0,)]


def test_the_investigator_cannot_tell_a_sampled_case(case_db):
    n = next(n for n in range(50) if sampling.consider(transfer(n)))
    case_id, = sampling.run(DAY)
    flagged = store.add_alert(transfer("model-only", "REVIEW", sender_node="1_B"))
    sampled, ordinary = (views.case_detail(store.get_row(c), LAN) for c in (case_id, flagged))
    assert sampled.keys() == ordinary.keys() and "origin" not in sampled
    assert sampled["reasons"] == ordinary["reasons"] == []
    assert "sample" not in repr((sampled, views.timeline(case_id), views.evidence(case_id)))
    assert views.case_detail(store.get_row(case_id), THU)["origin"] == "sample", n

    for _ in range(2):
        case = workflow.claim_next(LAN)
        case = workflow.assess(case.case_id, case.version, "unsure", "nothing stands out", LAN)
        assert "decision" not in views.scores(store.get_row(case.case_id), LAN)[0]


def test_only_finished_days_are_drawn(case_db, sql):
    now = datetime.now(timezone.utc)
    n = next(n for n in range(50) if sampling.consider(
        transfer(n, event_time=now.isoformat(), timestamp=now.isoformat())))
    sampling.run_due(now)
    assert sql("SELECT count(*) FROM sample_runs") == [(0,)], n
    sampling.run_due(now + timedelta(days=1))
    assert sql("SELECT count(*) FROM cases") == [(1,)]


def test_without_a_seed_nothing_is_kept(case_db, sql, monkeypatch):
    monkeypatch.setattr(sampling, "SEED", "")
    assert not any(sampling.consider(transfer(n)) for n in range(20))
    sampling.run_due()
    assert sql("SELECT count(*) FROM sample_candidates") == [(0,)]
