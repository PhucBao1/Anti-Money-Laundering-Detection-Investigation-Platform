"""
The gold leakage guard.

The gate that matters most is not "is amount positive". It is: does gold carry a
column derived from the label? The previous gold job emitted `historical_fraud_rate`
computed over rows that included the row being scored, and it took a model to a fake
ROC-AUC of 0.90. Nothing in the pipeline noticed.
"""
import pytest

from pipelines.quality.run_gx_validation import (
    VALID_PAYMENT_FORMATS,
    assert_no_label_leakage,
)


def test_clean_gold_columns_pass():
    assert_no_label_leakage(
        ["account", "out_degree", "out_amount", "in_degree", "in_amount", "updated_at"])


@pytest.mark.parametrize("column", [
    "historical_fraud_rate",
    "merchant_fraud_rate",
    "HISTORICAL_FRAUD_RATE",     # case must not matter
    "laundering_rate_30d",
    "account_target_enc",
])
def test_target_derived_columns_are_rejected(column):
    with pytest.raises(RuntimeError, match="label leakage"):
        assert_no_label_leakage(["account", column])


def test_the_label_itself_is_allowed():
    # is_laundering rides along as the training target. Deriving features FROM it
    # is the sin; carrying it is not.
    assert_no_label_leakage(["transaction_id", "is_laundering", "src_outdeg"])


def test_payment_formats_match_the_ingestion_contract():
    from libs.schemas.pydantic_models.transaction import PAYMENT_FORMATS
    assert set(VALID_PAYMENT_FORMATS) == PAYMENT_FORMATS
