"""
The training-time reconstruction of Flink's HOP windows.

The model reads these twelve numbers from Redis at scoring time, written by
`sender_velocity_1h` / `receiver_fanin_1h` — HOP(slide 5 minutes, size 1 hour). If the
training frame computes them over a plain trailing hour instead of the aligned grid,
the two differ by up to five minutes of traffic. For a mule mid-burst that is
`distinct_receivers_1h = 4` against `= 11`, and nothing anywhere raises.
"""
from datetime import datetime, timedelta

import pandas as pd
import pytest

from ml.aml.velocity import BUCKETS_PER_WINDOW, VELOCITY_FEATURES, add_velocity_features

BASE = datetime(2022, 9, 1, 0, 0, 0)


def frame(rows):
    """rows: (minute_offset, src, dst, from_bank, to_bank, amount)"""
    df = pd.DataFrame(rows, columns=["minute", "src", "dst", "from_bank", "to_bank", "amount_paid"])
    df["timestamp"] = [BASE + timedelta(minutes=int(m)) for m in df["minute"]]
    df["amount_received"] = df["amount_paid"]
    return df.sort_values("timestamp").reset_index(drop=True)


def test_a_transaction_never_sees_itself():
    # One transaction, nothing before it.
    out = add_velocity_features(frame([(0, 1, 2, 10, 20, 100.0)]))
    assert out.loc[0, "tx_count_1h"] == 0
    assert out.loc[0, "total_amount_1h"] == 0.0
    assert out.loc[0, "distinct_receivers_1h"] == 0


def test_the_window_is_aligned_to_the_five_minute_grid():
    """
    A transaction at 00:07 sits in the bucket starting 00:05. Its window is
    [23:05, 00:05) — so the transaction at 00:06, two minutes earlier and in the SAME
    bucket, is not in it. Flink has not emitted a window ending after 00:05 yet.
    """
    out = add_velocity_features(frame([
        (6, 1, 2, 10, 20, 100.0),
        (7, 1, 3, 10, 20, 200.0),
    ]))
    assert out.loc[1, "tx_count_1h"] == 0, "same 5-minute bucket is not yet visible"

    # A transaction in the NEXT bucket does see both.
    out = add_velocity_features(frame([
        (6, 1, 2, 10, 20, 100.0),
        (7, 1, 3, 10, 20, 200.0),
        (11, 1, 4, 10, 20, 50.0),
    ]))
    assert out.loc[2, "tx_count_1h"] == 2
    assert out.loc[2, "total_amount_1h"] == 300.0


def test_transactions_older_than_an_hour_leave_the_window():
    out = add_velocity_features(frame([
        (0, 1, 2, 10, 20, 100.0),     # 00:00
        (30, 1, 3, 10, 20, 100.0),    # 00:30, still inside the hour at 01:05
        (65, 1, 4, 10, 20, 100.0),    # 01:05 -> window [00:05, 01:05)
    ]))
    # The 00:00 transaction is in bucket 0; the window for bucket 13 (01:05) covers
    # buckets 1..12, i.e. 00:05 onwards. So only the 00:30 one counts.
    assert out.loc[2, "tx_count_1h"] == 1
    assert out.loc[2, "total_amount_1h"] == 100.0


def test_the_window_spans_exactly_twelve_buckets():
    assert BUCKETS_PER_WINDOW == 12


def test_distinct_receivers_counts_unique_counterparties():
    out = add_velocity_features(frame([
        (0, 1, 2, 10, 20, 10.0),
        (1, 1, 2, 10, 20, 10.0),   # same receiver again
        (2, 1, 3, 10, 21, 10.0),   # a different receiver, different bank
        (10, 1, 4, 10, 20, 10.0),
    ]))
    # The 00:10 transaction sees the three before it: receivers {2, 3}, banks {20, 21}.
    assert out.loc[3, "tx_count_1h"] == 3
    assert out.loc[3, "distinct_receivers_1h"] == 2
    assert out.loc[3, "distinct_banks_1h"] == 2


def test_distinct_counts_shrink_when_a_bucket_expires():
    """
    A Counter that only ever accumulated would report a lifetime distinct count, which
    is `dst_indeg`, not a window. The window must forget.
    """
    out = add_velocity_features(frame([
        (0, 1, 2, 10, 20, 10.0),    # receiver 2, bucket 0
        (30, 1, 3, 10, 20, 10.0),   # receiver 3
        (66, 1, 5, 10, 20, 10.0),   # window [00:05, 01:05): only receiver 3 remains
    ]))
    assert out.loc[2, "distinct_receivers_1h"] == 1


def test_cross_bank_ratio():
    out = add_velocity_features(frame([
        (0, 1, 2, 10, 10, 10.0),   # same bank
        (1, 1, 3, 10, 21, 10.0),   # crosses
        (2, 1, 4, 10, 22, 10.0),   # crosses
        (10, 1, 5, 10, 20, 10.0),
    ]))
    assert out.loc[3, "cross_bank_ratio_1h"] == pytest.approx(2 / 3)


def test_cross_bank_compares_banks_not_category_codes():
    rows = frame([
        (0, 1, 2, "888", "010", 10.0),   # same-bank pair, but distinct category sets
        (1, 1, 3, "888", "010", 10.0),
        (10, 1, 4, "888", "010", 10.0),
    ])
    # from_bank sees {"888"}; to_bank sees {"010"} — code 0 in both.
    rows["from_bank"] = rows["from_bank"].astype("category")
    rows["to_bank"] = rows["to_bank"].astype("category")

    out = add_velocity_features(rows)
    assert out.loc[2, "tx_count_1h"] == 2
    assert out.loc[2, "cross_bank_ratio_1h"] == 1.0, "888 -> 010 crosses banks"


def test_history_is_per_account():
    out = add_velocity_features(frame([
        (0, 1, 9, 10, 20, 10.0),    # account 1 sends
        (1, 2, 9, 11, 20, 999.0),   # account 2 sends
        (10, 1, 8, 10, 20, 10.0),   # account 1 again
    ]))
    assert out.loc[2, "tx_count_1h"] == 1, "account 2's traffic must not leak in"
    assert out.loc[2, "total_amount_1h"] == 10.0


def test_receiver_fan_in_is_keyed_on_the_receiver():
    # Three distinct senders pay one account: the GATHER half of gather-scatter, which
    # no sender-side feature can see.
    out = add_velocity_features(frame([
        (0, 1, 99, 10, 90, 100.0),
        (1, 2, 99, 11, 90, 100.0),
        (2, 3, 99, 12, 90, 100.0),
        (10, 4, 99, 13, 90, 100.0),
    ]))
    assert out.loc[3, "tx_count_in_1h"] == 3
    assert out.loc[3, "distinct_senders_1h"] == 3
    assert out.loc[3, "distinct_sender_banks_1h"] == 3
    # The sender side of that same row sees nothing: account 4 has never sent before.
    assert out.loc[3, "tx_count_1h"] == 0


def test_missing_history_is_zero_not_nan():
    out = add_velocity_features(frame([(0, 1, 2, 10, 20, 100.0)]))
    assert out[VELOCITY_FEATURES].isna().sum().sum() == 0


def test_feature_names_match_the_redis_fields():
    """
    The model consumes these keys whether they came from here or from the online store.
    A rename on one side alone is silent: the missing key falls back to its default.
    """
    from services.feature_materializer.src.redis_sink import RedisFeatureSink
    assert set(VELOCITY_FEATURES) <= RedisFeatureSink.ALLOWED_FIELDS


def test_the_three_feature_lists_agree():
    """
    `ml.aml.config` names the training columns, `libs.features.aml` names the serving
    ones, and `ml.aml.velocity` names what this module produces. A rename in one place
    is silent: `build_features` fills the missing column with 0.0 and the model quietly
    scores every transaction as if the account had been idle for an hour.
    """
    import ml.aml.config as config
    from libs.features.aml import (
        FEATURE_COLUMNS, RECEIVER_FANIN_COLUMNS, SENDER_VELOCITY_COLUMNS)

    assert FEATURE_COLUMNS == config.EDGE_FEATURES
    assert SENDER_VELOCITY_COLUMNS + RECEIVER_FANIN_COLUMNS == VELOCITY_FEATURES
    assert config.VELOCITY_FEATURES == VELOCITY_FEATURES


def test_serving_reads_fan_in_from_the_receivers_hash(monkeypatch):
    """Fan-in is stored under the receiver's key; the sender's hash holds somebody else's."""
    from services.model_serving.src.services import feature_service
    from services.model_serving.src.utils.feature_validator import DEFAULT_VELOCITY_FEATURES

    hashes = {"SRC": {"distinct_receivers_1h": 7, "distinct_senders_1h": 99},
              "DST": {"distinct_receivers_1h": 99, "distinct_senders_1h": 5}}
    monkeypatch.setattr(feature_service, "account_states",
                        lambda src, dst: ({src: {}, dst: {}}, set()))
    monkeypatch.setattr(feature_service, "get_velocity_features",
                        lambda node: {**DEFAULT_VELOCITY_FEATURES, **hashes[node]})

    velocity = feature_service.get_online_features("SRC", "DST")["velocity"]
    assert velocity["distinct_receivers_1h"] == 7
    assert velocity["distinct_senders_1h"] == 5
