"""
Chaos: the online stores are down.

The point is not "no 500". The point is WHICH features are lost and what that does
to the decision:

  Redis (velocity/fan-in) down -> the rules engine goes quiet. The model is
      untouched, because its features do not come from Redis.
  Feast (account history) down -> the model sees a cold account: zero prior degree,
      zero cumulative amount. That is not a made-up default; it is exactly what the
      training frame recorded for an account's first transaction. Scoring proceeds
      on the transaction's own features.

Both are degradations we can name. A crash, or a silent None, is not.
"""

from services.model_serving.src.services import feature_service, redis_feature_service
from services.model_serving.src.utils.feature_validator import (
    DEFAULT_ACCOUNT_STATE, DEFAULT_VELOCITY_FEATURES)
from tests.conftest import requires_model

pytestmark = requires_model


def test_redis_down_yields_default_velocity(monkeypatch):
    def explode(*_a, **_k):
        raise ConnectionError("Redis connection refused")

    monkeypatch.setattr(redis_feature_service.redis_client, "hgetall", explode)
    assert redis_feature_service.get_velocity_features("020_X") == DEFAULT_VELOCITY_FEATURES


def test_redis_miss_is_not_an_error(monkeypatch):
    # An account with no recent activity looks the same as an empty hash.
    monkeypatch.setattr(redis_feature_service.redis_client, "hgetall", lambda k: {})
    assert redis_feature_service.get_velocity_features("020_X") == DEFAULT_VELOCITY_FEATURES


def test_stale_features_are_discarded(monkeypatch):
    from datetime import datetime, timedelta, timezone
    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    monkeypatch.setattr(redis_feature_service.redis_client, "hgetall",
                        lambda k: {"tx_count_1h": "99", "updated_at": old})

    # A two-hour-old velocity reading is worse than none: it would tell the rules
    # engine about a burst that is long over.
    assert redis_feature_service.get_velocity_features("020_X")["tx_count_1h"] == 0


def test_a_partial_hash_fills_only_the_missing_half(monkeypatch):
    from datetime import datetime, timezone
    fresh = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(redis_feature_service.redis_client, "hgetall",
                        lambda k: {"tx_count_1h": "7", "updated_at": fresh})

    # The sender-side view has written; the fan-in view has not yet.
    features = redis_feature_service.get_velocity_features("020_X")
    assert features["tx_count_1h"] == 7
    assert features["distinct_senders_1h"] == 0


def test_feast_down_scores_the_account_as_cold(monkeypatch):
    def explode(_nodes):
        raise ConnectionError("Feast unavailable")

    monkeypatch.setattr(feature_service, "fetch_account_states", explode)
    monkeypatch.setattr(feature_service, "get_velocity_features",
                        lambda node: dict(DEFAULT_VELOCITY_FEATURES))

    bundle = feature_service.get_online_features("020_A", "03196_B")
    assert bundle["src_state"] == DEFAULT_ACCOUNT_STATE
    assert bundle["dst_state"] == DEFAULT_ACCOUNT_STATE


def test_everything_down_still_returns_a_decision(serving_app, monkeypatch):
    monkeypatch.setattr(feature_service, "fetch_account_states",
                        lambda nodes: (_ for _ in ()).throw(ConnectionError("down")))
    monkeypatch.setattr(feature_service, "get_velocity_features",
                        lambda node: dict(DEFAULT_VELOCITY_FEATURES))

    response = serving_app.decide()
    assert response.status_code == 200
    body = response.json()
    assert body["decision"] in ("APPROVE", "REVIEW", "BLOCK")
    assert isinstance(body["risk_score"], float)
