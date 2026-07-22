"""
The materializer merges two Flink streams into one Redis hash per account.

The property that matters: a fan-in write must not erase the velocity fields
already under that key, and vice versa. If it does, whichever stream wrote last
wins and the model sees half its features as defaults — silently, because a
missing hash field looks exactly like an account with no activity.
"""
from unittest.mock import MagicMock

import pytest

from services.feature_materializer.src.redis_sink import RedisFeatureSink

VELOCITY_MSG = {
    "account": "020_800104D70",
    "window_start": "2022-09-01T00:00:00",
    "window_end": "2022-09-01T01:00:00",
    "tx_count_1h": 7,
    "total_amount_1h": 5000.0,
    "avg_amount_1h": 714.28,
    "max_amount_1h": 2000.0,
    "distinct_receivers_1h": 5,
    "distinct_banks_1h": 3,
    "cross_bank_ratio_1h": 0.85,
}
FANIN_MSG = {
    "account": "020_800104D70",
    "window_start": "2022-09-01T00:00:00",
    "window_end": "2022-09-01T01:00:00",
    "tx_count_in_1h": 12,
    "total_amount_in_1h": 9000.0,
    "avg_amount_in_1h": 750.0,
    "distinct_senders_1h": 11,
    "distinct_sender_banks_1h": 6,
}


@pytest.fixture
def sink(monkeypatch):
    s = RedisFeatureSink.__new__(RedisFeatureSink)   # skip the real redis connection
    s.client = MagicMock()
    return s


def written(sink):
    return sink.client.hset.call_args.kwargs["mapping"]


def test_key_is_the_graph_node(sink):
    sink.write_features(VELOCITY_MSG["account"], VELOCITY_MSG)
    key = sink.client.hset.call_args.args[0]
    assert key == "fraud:feature:velocity:020_800104D70"


def test_velocity_and_fanin_fields_are_disjoint():
    # This is what lets both streams HSET into the same key safely.
    velocity = {k for k in VELOCITY_MSG if k in RedisFeatureSink.ALLOWED_FIELDS}
    fanin = {k for k in FANIN_MSG if k in RedisFeatureSink.ALLOWED_FIELDS}
    assert velocity and fanin
    assert not velocity & fanin


def test_each_write_touches_only_its_own_fields(sink):
    sink.write_features(VELOCITY_MSG["account"], VELOCITY_MSG)
    velocity_written = set(written(sink)) - {"updated_at"}

    sink.write_features(FANIN_MSG["account"], FANIN_MSG)
    fanin_written = set(written(sink)) - {"updated_at"}

    # HSET is field-scoped, so the fan-in write cannot clear the velocity fields.
    assert not velocity_written & fanin_written
    assert "tx_count_1h" not in fanin_written


def test_window_bounds_are_not_stored_as_features(sink):
    # window_start/window_end ride along in the message but are not features; the
    # model would read them as numbers.
    sink.write_features(VELOCITY_MSG["account"], VELOCITY_MSG)
    assert "window_start" not in written(sink)
    assert "window_end" not in written(sink)


def test_updated_at_is_timezone_aware(sink):
    # model_serving's freshness check subtracts this from datetime.now(timezone.utc);
    # a naive timestamp raises TypeError there.
    from datetime import datetime
    sink.write_features(VELOCITY_MSG["account"], VELOCITY_MSG)
    assert datetime.fromisoformat(written(sink)["updated_at"]).tzinfo is not None


def test_a_message_with_no_known_fields_is_rejected(sink):
    # Better to fail and let the consumer re-deliver than to silently write a hash
    # holding nothing but a fresh updated_at, which reads as "account is idle".
    with pytest.raises(ValueError):
        sink.write_features("020_800104D70", {"account": "020_800104D70", "tx_count_1m": 3})
    sink.client.hset.assert_not_called()


def test_ttl_is_set_on_every_write(sink):
    sink.write_features(VELOCITY_MSG["account"], VELOCITY_MSG)
    sink.client.expire.assert_called_once_with(
        "fraud:feature:velocity:020_800104D70", RedisFeatureSink.VELOCITY_TTL_SECONDS)


ACCOUNT_STATE_MSG = {"out_degree": 1277, "out_amount": 8_400_000.0,
                     "in_degree": 12, "in_amount": 60_000.0}


def test_account_state_has_no_ttl(sink):
    """
    Velocity expires in five minutes; cumulative state must not expire at all.
    An account quiet for a week still has 1,277 prior transfers, and Flink would
    never know to rewrite a key it believes it already wrote.
    """
    sink.write_account_state("020_800104D70", ACCOUNT_STATE_MSG)

    sink.client.expire.assert_not_called()
    assert sink.client.hset.call_args.args[0] == "fraud:feature:account:020_800104D70"


def test_account_state_and_velocity_live_under_different_keys(sink):
    sink.write_account_state("020_X", ACCOUNT_STATE_MSG)
    account_key = sink.client.hset.call_args.args[0]

    sink.write_features("020_X", VELOCITY_MSG)
    velocity_key = sink.client.hset.call_args.args[0]

    # Same account, two lifetimes: one expires, one does not.
    assert account_key != velocity_key


def test_a_tombstone_deletes_the_account_state(sink):
    # upsert-kafka retracts a key by writing a null value.
    sink.delete_account_state("020_X")
    sink.client.delete.assert_called_once_with("fraud:feature:account:020_X")


def test_account_state_rejects_a_message_with_no_known_fields(sink):
    with pytest.raises(ValueError):
        sink.write_account_state("020_X", {"tx_count_1h": 5})
    sink.client.hset.assert_not_called()


def test_only_the_four_model_features_are_written(sink):
    noisy = {**ACCOUNT_STATE_MSG, "window_start": "2022-09-01", "account": "020_X"}
    sink.write_account_state("020_X", noisy)

    written = set(sink.client.hset.call_args.kwargs["mapping"]) - {"updated_at"}
    assert written == {"out_degree", "out_amount", "in_degree", "in_amount"}
