"""
Scoring, against the real trained LightGBM bundle.

The old test mocked XGBoost, IsolationForest and an autoencoder and asserted their
weighted average — it verified arithmetic, not that the service could score a
transaction. Here the artifact on disk is loaded and asked for real probabilities.
"""
from datetime import datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

MODEL = REPO / "artifacts" / "aml_lgbm.pkl"
pytestmark = pytest.mark.skipif(not MODEL.exists(), reason="trained AML model not present")

from libs.features.aml import FEATURE_COLUMNS  # noqa: E402
from libs.schemas.pydantic_models.transaction import TransactionRequest  # noqa: E402


@pytest.fixture(scope="module")
def ensemble():
    import services.model_serving.src.services.ensemble_service as module
    from services.model_serving.src.core.config import settings

    # The artifact on disk, not the registry: these tests must not need MLflow running.
    settings.MODEL_SOURCE = "file"
    settings.AML_MODEL_PATH = str(MODEL)
    module._bundle = None
    return module


def txn(**overrides) -> TransactionRequest:
    base = dict(
        event_time=datetime(2022, 9, 1, 3, 0),
        from_bank="020", from_account="800104D70",
        to_bank="03196", to_account="800107150",
        amount_paid=6794.63, pay_currency="US Dollar",
        amount_received=6794.63, recv_currency="US Dollar",
        payment_format="Reinvestment",
    )
    return TransactionRequest(**{**base, **overrides}).with_derived_id()


QUIET = {
    "src_state": {"out_degree": 40, "out_amount": 200_000.0, "in_degree": 5, "in_amount": 9_000.0},
    "dst_state": {"out_degree": 3, "out_amount": 1_000.0, "in_degree": 12, "in_amount": 60_000.0},
    "velocity": {},
}


def test_the_bundle_carries_its_encoders_and_threshold(ensemble):
    bundle = ensemble.get_bundle()
    assert set(bundle) >= {"model", "threshold", "encoders"}
    # Not a literal: the feature set grew when the windowed features became model
    # inputs, and a stale number here would have hidden a stale artifact.
    assert bundle["model"].n_features_ == len(FEATURE_COLUMNS)


def test_scores_a_real_transaction(ensemble):
    result = ensemble.compute_final_risk(txn(), QUIET)
    assert 0.0 <= result["model_score"] <= 1.0
    assert 0.0 <= result["final_score"] <= 1.0
    assert len(result["model_features"]) == len(FEATURE_COLUMNS)


def test_lowercased_payment_format_still_encodes(ensemble):
    """
    The ingestion contract lowercases payment_format; the encoders were fitted on
    "Reinvestment". If the lookup were case-sensitive every live transaction would
    encode to -1 — a legal value, so nothing would ever raise.
    """
    features = ensemble.model_features(txn(payment_format="reinvestment"), QUIET)
    assert features["pay_format_c"] != -1
    assert features["pay_format_c"] == ensemble.model_features(
        txn(payment_format="Reinvestment"), QUIET)["pay_format_c"]


def test_unknown_currency_encodes_to_minus_one(ensemble):
    # Validation rejects unknown payment_format, but currency is a free string.
    features = ensemble.model_features(
        txn(pay_currency="Dogecoin", recv_currency="Dogecoin"), QUIET)
    assert features["pay_currency_c"] == -1


def test_cold_account_has_zero_history(ensemble):
    features = ensemble.model_features(txn(), {"src_state": None, "dst_state": None})
    assert features["src_outdeg"] == 0.0
    assert features["src_amt_cum"] == 0.0


def test_rules_alone_escalate_to_review_but_never_block(ensemble):
    """
    Rules are heuristics. They may put a transaction in front of an analyst; they may
    never freeze a customer's money on their own — that is the model's call, against
    its own fitted threshold.

    The old policy got this backwards in both directions: RULE_WEIGHT (0.2) sat BELOW
    REVIEW_THRESHOLD (0.23), so a rule score of 1.0 could not raise even an alert,
    while BLOCK sat at an absolute 0.50 that a model at a 0.1% base rate never reaches.
    A textbook gather-scatter mule was APPROVED.
    """
    from services.model_serving.src.services.inference_service import classify

    # 0.0 = the very bottom of the risk distribution. The rules alone must still be able to
    # raise an alert from there, and must never be able to block from there.
    assert classify(model_risk=0.0, rule_score=1.0) == "REVIEW"
    assert classify(model_risk=0.0, rule_score=0.0) == "APPROVE"


def test_the_block_threshold_comes_from_the_trained_bundle(ensemble):
    """
    Not a constant in config: the bundle carries the threshold fitted on validation, so a
    retrain moves the operating point without anyone editing code.

    And it is a PERCENTILE of historical risk, in [0,1] — the same units whether one model
    produced the score or two. That is the only reason a GBM-only bundle and an ensemble
    bundle can share one threshold and one line in classify(): the two models' margins are
    not commensurable (LightGBM's reach 338, the graph head's are single digits), so a
    threshold on a blend of raw margins would hand the decision to whichever model happens
    to be more spread out.

    It is also the sentence an operations team can be held to: "block the top 0.13% of
    traffic", rather than "block above a margin of 122.683".
    """
    from services.model_serving.src.services.inference_service import block_threshold

    bundle = ensemble.get_bundle()
    fitted = bundle["margin_ranker"].predict_one(bundle["margin_threshold"])

    assert block_threshold() == pytest.approx(fitted)
    assert 0.0 < block_threshold() < 1.0
    # A model scoring exactly at its own fitted line blocks, with no help from rules.
    assert classify_at(fitted) == "BLOCK"
    assert classify_at(fitted - 1e-9) != "BLOCK"


def test_the_decision_is_unchanged_by_moving_it_onto_the_percentile_scale(ensemble):
    """
    The scale changed; the decisions must not have. MarginRanker is monotone, so thresholding
    the percentile is the same partition of transactions as thresholding the margin — this is
    a refactor for interpretability and for the ensemble, and it is allowed to cost nothing.
    """
    bundle = ensemble.get_bundle()
    ranker, margin_thr = bundle["margin_ranker"], bundle["margin_threshold"]

    for margin in (-50.0, -5.0, 0.0, margin_thr - 1.0, margin_thr, margin_thr + 1.0, 300.0):
        on_margin = margin >= margin_thr
        on_risk = ranker.predict_one(margin) >= ranker.predict_one(margin_thr)
        assert on_margin == on_risk, f"margin {margin} decides differently on the two scales"


def test_the_bundle_knows_what_its_own_threshold_blocks(ensemble):
    """
    What the floor was pretending to be.

    MIN_BLOCK_THRESHOLD existed to stop a degenerate bundle blocking the whole platform,
    and every value it ever held ended up BECOMING the operating point instead — 0.02 quietly
    overrode a fitted 0.0138, and its replacement (0.001) was a guess against a different
    model's base rate. A constant cannot know what a threshold should be.

    The bundle ships its own validation margin distribution, so the real question — how much
    traffic does this threshold actually stop — is answerable before a single request arrives.
    """
    from services.model_serving.src.core.config import settings

    bundle = ensemble.get_bundle()
    rate = bundle["margin_ranker"].block_rate(bundle["margin_threshold"])

    assert 0.0 < rate <= settings.BLOCK_RATE_CEILING, (
        f"this threshold blocks {rate:.2%} of traffic: 0% is a disabled model and anything "
        f"above {settings.BLOCK_RATE_CEILING:.0%} is an outage, not a decision")


def test_the_score_the_service_reports_is_a_real_probability(ensemble):
    """
    Serving must score THROUGH the calibrator. The raw model tops out near 0.28 on this
    data, so a raw score compared against a calibrated threshold compares two different
    quantities — and a number an analyst cannot read is a number they cannot act on.
    """
    from libs.features.aml import feature_vector

    bundle = ensemble.get_bundle()
    assert "calibrator" in bundle

    result = ensemble.compute_final_risk(txn(), QUIET)
    raw = float(bundle["model"].predict_proba(
        [feature_vector(result["model_features"])])[0][1])

    assert result["model_score"] == pytest.approx(bundle["calibrator"].predict_one(raw))


def classify_at(model_risk: float) -> str:
    from services.model_serving.src.services.inference_service import classify
    return classify(model_risk=model_risk, rule_score=0.0)


def test_velocity_moves_the_model_and_not_only_the_rules(ensemble):
    """
    The windowed features are model inputs now, not only rules inputs.

    This test used to assert the opposite — that the model score was unchanged —
    because the platform computed velocity, served it from Redis, and then handed the
    model twelve zeros. Feeding them in moved recall@1%FPR from 0.360 to 0.402 on the
    09-03 window, at the same alert budget.
    """
    quiet = ensemble.compute_final_risk(txn(), QUIET)
    busy = ensemble.compute_final_risk(txn(), {**QUIET, "velocity": {
        "distinct_receivers_1h": 12, "cross_bank_ratio_1h": 0.9, "tx_count_1h": 25,
        "total_amount_1h": 2_000_000.0}})

    assert busy["model_features"]["distinct_receivers_1h"] == 12
    assert quiet["model_features"]["distinct_receivers_1h"] == 0
    # The MARGIN, not the calibrated probability: isotonic is a step function and can map
    # two genuinely different scores onto the same number (see the test below).
    assert busy["model_margin"] != quiet["model_margin"], "the model must see the burst"
    assert busy["final_score"] > quiet["final_score"]


def test_the_queue_is_ranked_on_a_scale_that_cannot_flatten(ensemble):
    """
    Two different collapses, both of which flattened the top of the analyst queue.

    ISOTONIC is a step function. Fitted on a validation set with few positives it collapses
    hard, so two transactions the model genuinely separated came out at the same probability.

    THE SIGMOID is worse, and it was hiding underneath. LightGBM trained with a class weight
    against a 0.1% base rate produces summed leaf values past 37, and sigmoid(37) is exactly
    1.0 in float64. On 400,000 real gold rows, 1,097 came back at probability 1.0 — one
    distinct value covering 931 distinct margins that spanned a logit range of 36.7 to 338.4.
    Those 1,097 rows are the top of the queue. They were ordered by nothing.

    Ranking the same rows on the margin instead: at a 0.05% alert budget, 47 laundering
    caught instead of 16, at 23.5% precision instead of 8.0%. Same trees, same weights.

    So the queue ranks on the MARGIN (through its percentile), and the calibrated probability
    — which ties, by construction — decides nothing and is only shown.
    """
    import numpy as np

    calibrator = ensemble.get_bundle()["calibrator"]
    steps = np.unique(calibrator(np.linspace(0.0, 1.0, 5_000)))
    assert len(steps) < 200, (
        f"this guard assumes a coarse calibrator; it has {len(steps)} steps, so the "
        f"collapse may no longer be the risk it was")

    quiet = ensemble.compute_final_risk(txn(), QUIET)
    busy = ensemble.compute_final_risk(txn(), {**QUIET, "velocity": {
        "distinct_receivers_1h": 12, "cross_bank_ratio_1h": 0.9, "tx_count_1h": 25,
        "total_amount_1h": 2_000_000.0}})

    # The calibrated scores may well be equal — that is the whole point.
    assert busy["final_score"] != quiet["final_score"], "the queue must still order these"
    assert busy["model_margin"] > quiet["model_margin"]
    assert busy["model_risk"] > quiet["model_risk"]


def test_a_transaction_with_no_velocity_scores_as_idle(ensemble):
    # A Redis miss, or an account genuinely quiet for the hour. Zeros — which is what
    # the training frame recorded for an account with no activity in its window.
    features = ensemble.model_features(txn(), {**QUIET, "velocity": {}})
    assert features["tx_count_1h"] == 0.0
    assert features["distinct_senders_1h"] == 0.0
