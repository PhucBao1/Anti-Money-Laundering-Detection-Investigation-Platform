"""
The lakehouse training source. No catalog is contacted here — only the two
conversions that were wrong the first time it ran against a real table.
"""
import pandas as pd

from ml.aml import config as C
from ml.aml.gold_source import DROPPED, RENAMES, _before


def test_the_time_filter_carries_a_zone_offset():
    """
    `gold.transaction_features.event_time` is an Iceberg timestamptz, and pyiceberg
    rejects a literal without an offset: "Missing zone offset (must be ISO-8601)".
    The source timestamps are naive and Spark read them under a UTC session.
    """
    assert _before("2022-09-05") == "event_time <= '2022-09-05T00:00:00+00:00'"
    # An already-zoned end_time must be converted, not double-localised.
    assert _before(pd.Timestamp("2022-09-05 07:00", tz="Asia/Ho_Chi_Minh")) == \
        "event_time <= '2022-09-05T00:00:00+00:00'"


def test_gold_column_names_are_translated_to_the_training_frame():
    # The trainer indexes features by name; `payment_format` would encode to nothing
    # and `event_time` would leave the frame with no `timestamp` to sort by.
    assert RENAMES == {"event_time": "timestamp", "payment_format": "pay_format"}
    assert set(DROPPED) == {"processed_at", "event_date"}


def test_gold_carries_every_feature_the_model_consumes():
    """
    Spark writes 27 features; the trainer asks for C.EDGE_FEATURES. The three encoded
    categoricals are derived from the raw columns after the train split, so they are
    the only ones gold is not expected to hold.
    """
    from pipelines.spark.velocity import VELOCITY_FEATURES

    encoded = {c for c in C.EDGE_FEATURES if c.endswith("_c")}
    assert len(encoded) == 3
    assert set(C.VELOCITY_FEATURES) == set(VELOCITY_FEATURES)
    # Everything else is written verbatim by gold_features.transaction_features.
    assert set(C.EDGE_FEATURES) - encoded - set(VELOCITY_FEATURES) == {
        "log_paid", "log_recv", "amt_ratio", "same_currency", "cross_bank", "self_loop",
        "hour", "dow", "src_outdeg", "dst_indeg", "src_amt_cum", "dst_amt_cum"}


def test_the_ab_flag_is_rejected_against_gold():
    """
    Gold always carries the windowed columns. `--no-velocity --source gold` would look
    like the CSV A/B and silently be a different experiment.
    """
    source = (C.PROJECT_ROOT / "ml" / "aml" / "train_gbm.py").read_text()
    assert 'ap.error("--no-velocity is a CSV-path A/B; pass --source csv")' in source
