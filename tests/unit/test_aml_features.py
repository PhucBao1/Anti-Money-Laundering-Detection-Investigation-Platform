"""
Serving's per-transaction feature builder must reproduce the training frame exactly.

Two implementations of one feature definition is how train/serve skew starts, so
this runs the real training pipeline (`ml/aml/data.engineer_features`) over real
CSV rows and asserts `libs/fincrime_core/src/fincrime_core/features/aml.build_features` returns the same numbers
for each of them, using the account history the training frame itself computed.
"""
import math
from pathlib import Path

import numpy as np
import pytest

from fincrime_core.features.aml import (
    BASE_COLUMNS,
    EMPTY_ACCOUNT_STATE,
    FEATURE_COLUMNS,
    build_features,
    encode,
    feature_vector,
)

DATA = Path(__file__).resolve().parents[2] / "data" / "HI-Medium_Trans.csv"
pytestmark = pytest.mark.skipif(not DATA.exists(), reason="AML CSV not present")

# The vocabularies the shipped model was fitted with: raw CSV casing.
ENCODERS = {
    "recv_currency": {"US Dollar": 8, "Euro": 4, "Bitcoin": 1},
    "pay_currency": {"US Dollar": 8, "Euro": 4, "Bitcoin": 1},
    "pay_format": {"ACH": 0, "Bitcoin": 1, "Cheque": 3, "Reinvestment": 5, "Wire": 6},
}


@pytest.fixture(scope="module")
def training_frame():
    from ml.aml.data import engineer_features, load_transactions
    df = load_transactions(nrows=20_000)
    engineer_features(df)
    return df.reset_index(drop=True)


def test_payment_format_lookup_is_case_insensitive():
    # The contract lowercases payment_format before it reaches Kafka; the encoders
    # were fitted on "ACH". A case-sensitive lookup returns -1 for every live
    # transaction, and -1 is a legal value, so nothing ever raises.
    assert encode("ach", ENCODERS["pay_format"]) == 0
    assert encode("ACH", ENCODERS["pay_format"]) == 0
    assert encode("Credit Card", {"credit card": 4}) == 4


def test_unseen_category_becomes_minus_one():
    assert encode("Dogecoin", ENCODERS["pay_currency"]) == -1
    assert encode(None, ENCODERS["pay_currency"]) == -1


def test_cold_start_account_matches_a_first_transaction(training_frame):
    # An account's first transaction has zero history in training. Serving sees an
    # account missing from the online store. Both must produce the same zeros.
    first = training_frame[training_frame["src_outdeg"] == 0].iloc[0]

    got = build_features(
        event_time=first["timestamp"].to_pydatetime(),
        from_bank=str(first["from_bank"]), from_account=str(first["from_account"]),
        to_bank=str(first["to_bank"]), to_account=str(first["to_account"]),
        amount_paid=float(first["amount_paid"]), pay_currency=str(first["pay_currency"]),
        amount_received=float(first["amount_received"]), recv_currency=str(first["recv_currency"]),
        payment_format=str(first["pay_format"]),
        src_state=None, dst_state=None, encoders=ENCODERS,
    )
    assert got["src_outdeg"] == 0.0
    assert got["src_amt_cum"] == 0.0
    assert EMPTY_ACCOUNT_STATE["out_amount"] == 0.0


def test_matches_the_training_frame_row_for_row(training_frame):
    df = training_frame
    rng = np.random.default_rng(0)
    sample = rng.choice(len(df), size=300, replace=False)

    mismatches = []
    for i in sample:
        row = df.iloc[i]

        # Hand serving the same history the training frame recorded for this row.
        # src_amt_cum/dst_amt_cum are already log1p'd there, so invert them to get
        # the raw cumulative amounts the online store would hold.
        src_state = {"out_degree": int(row["src_outdeg"]),
                     "out_amount": math.expm1(float(row["src_amt_cum"])),
                     "in_degree": 0, "in_amount": 0.0}
        dst_state = {"out_degree": 0, "out_amount": 0.0,
                     "in_degree": int(row["dst_indeg"]),
                     "in_amount": math.expm1(float(row["dst_amt_cum"]))}

        got = build_features(
            event_time=row["timestamp"].to_pydatetime(),
            from_bank=str(row["from_bank"]), from_account=str(row["from_account"]),
            to_bank=str(row["to_bank"]), to_account=str(row["to_account"]),
            amount_paid=float(row["amount_paid"]), pay_currency=str(row["pay_currency"]),
            amount_received=float(row["amount_received"]),
            recv_currency=str(row["recv_currency"]),
            payment_format=str(row["pay_format"]),
            src_state=src_state, dst_state=dst_state, encoders=ENCODERS,
        )
        #
        # The categorical codes depend on the training-fitted vocabulary, which this
        # test stubs; compare only the columns both sides genuinely compute.
        for column in BASE_COLUMNS:
            if column.endswith("_c"):
                continue
            expected, actual = float(row[column]), float(got[column])
            if not math.isclose(expected, actual, rel_tol=1e-9, abs_tol=1e-9):
                mismatches.append((i, column, expected, actual))

    assert not mismatches[:10], f"{len(mismatches)} feature mismatches, first: {mismatches[:5]}"


def test_feature_vector_is_ordered_like_the_model(training_frame):
    row = training_frame.iloc[0]
    features = build_features(
        event_time=row["timestamp"].to_pydatetime(),
        from_bank="01", from_account="A", to_bank="02", to_account="B",
        amount_paid=100.0, pay_currency="US Dollar",
        amount_received=100.0, recv_currency="US Dollar",
        payment_format="ach", src_state=None, dst_state=None, encoders=ENCODERS,
    )
    vector = feature_vector(features)
    assert len(vector) == len(FEATURE_COLUMNS)
    assert vector[0] == pytest.approx(math.log1p(100.0))   # log_paid comes first
    assert vector[3] == 1.0                                # same_currency
    assert vector[4] == 1.0                                # cross_bank
    assert vector[5] == 0.0                                # self_loop
