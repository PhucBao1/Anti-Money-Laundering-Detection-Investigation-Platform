"""
Where the model's four strongest features come from, and in what order.

    1. Redis, written by Flink's running aggregate — current to the last event
    2. Feast, materialised nightly — up to a day stale
    3. Zeros — a genuinely cold account

Training computed src_outdeg from the rows immediately preceding each transaction.
Serving it from the nightly snapshot alone meant an account moving forty transfers a
day was scored with a degree tens of units behind — the same feature definition, a
different freshness. This test pins the order that closes that gap, and pins the
degradation path when each source is unavailable.
"""
import pytest

from services.model_serving.src.services import feature_service
from services.model_serving.src.utils.feature_validator import DEFAULT_ACCOUNT_STATE
from services.model_serving.src.utils.feature_validator import DEFAULT_VELOCITY_FEATURES

FRESH = {"out_degree": 1277, "out_amount": 8_400_000.0, "in_degree": 12, "in_amount": 60_000.0}
NIGHTLY = {"out_degree": 1240, "out_amount": 8_100_000.0, "in_degree": 11, "in_amount": 59_000.0,
           "distinct_receivers": 7, "distinct_senders": 2}

SRC, DST = "020_800104D70", "03196_800107150"


@pytest.fixture(autouse=True)
def _no_velocity(monkeypatch):
    monkeypatch.setattr(feature_service, "get_velocity_features",
                        lambda node: dict(DEFAULT_VELOCITY_FEATURES))


def stub_redis(monkeypatch, table: dict):
    monkeypatch.setattr(feature_service, "get_account_state", lambda node: table.get(node))


def stub_feast(monkeypatch, table: dict | Exception):
    def fetch(nodes):
        if isinstance(table, Exception):
            raise table
        return {node: table[node] for node in nodes if node in table}
    monkeypatch.setattr(feature_service, "fetch_account_states", fetch)


def test_redis_wins_when_it_has_the_account(monkeypatch):
    stub_redis(monkeypatch, {SRC: FRESH, DST: FRESH})
    stub_feast(monkeypatch, {SRC: NIGHTLY, DST: NIGHTLY})

    states, _ = feature_service.account_states(SRC, DST)
    assert states[SRC]["out_degree"] == 1277, "the nightly snapshot must not shadow Flink"


def test_feast_is_consulted_only_for_the_accounts_redis_missed(monkeypatch):
    stub_redis(monkeypatch, {SRC: FRESH})          # dst missing
    asked = []

    def fetch(nodes):
        asked.extend(nodes)
        return {node: NIGHTLY for node in nodes}
    monkeypatch.setattr(feature_service, "fetch_account_states", fetch)

    states, _ = feature_service.account_states(SRC, DST)

    assert asked == [DST], "no point paying for a Feast lookup Redis already answered"
    assert states[SRC]["out_degree"] == 1277
    assert states[DST]["out_degree"] == 1240


def test_a_total_miss_scores_the_account_as_cold(monkeypatch):
    stub_redis(monkeypatch, {})
    stub_feast(monkeypatch, {})

    states, _ = feature_service.account_states(SRC, DST)
    # Zeros are not a placeholder: the training frame recorded exactly this for an
    # account's first transaction.
    assert states[SRC] == DEFAULT_ACCOUNT_STATE
    assert states[DST] == DEFAULT_ACCOUNT_STATE


def test_a_feast_outage_degrades_rather_than_raises(monkeypatch):
    stub_redis(monkeypatch, {})
    stub_feast(monkeypatch, ConnectionError("registry unreachable"))

    states, _ = feature_service.account_states(SRC, DST)
    assert states[SRC] == DEFAULT_ACCOUNT_STATE


def test_redis_alone_is_enough_when_feast_is_down(monkeypatch):
    """The point of the Flink path: a Feast outage stops mattering for hot accounts."""
    stub_redis(monkeypatch, {SRC: FRESH, DST: FRESH})
    stub_feast(monkeypatch, ConnectionError("registry unreachable"))

    states, _ = feature_service.account_states(SRC, DST)
    assert states[SRC]["out_degree"] == 1277
    assert states[DST]["in_degree"] == 12


def test_the_bundle_maps_states_onto_the_right_endpoints(monkeypatch):
    stub_redis(monkeypatch, {SRC: FRESH, DST: NIGHTLY})
    stub_feast(monkeypatch, {})

    bundle = feature_service.get_online_features(SRC, DST)
    # src_state feeds src_outdeg/src_amt_cum; dst_state feeds dst_indeg/dst_amt_cum.
    # Swapping them would be silent: both are dicts of the same shape.
    assert bundle["src_state"]["out_degree"] == 1277
    assert bundle["dst_state"]["out_degree"] == 1240
