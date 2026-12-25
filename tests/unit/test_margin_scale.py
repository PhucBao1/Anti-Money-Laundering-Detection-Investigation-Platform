"""
The scale a decision is taken on.

A LightGBM trained against a 0.1% base rate with a class weight produces summed leaf values
that routinely pass 37 — and sigmoid(37) is exactly 1.0 in float64. Measured on 400,000 real
gold rows: 1,097 came back at probability 1.0. One distinct probability. 931 distinct margins,
spanning a logit range of 36.7 to 338.4.

That tie sits exactly where the decision boundary is, so it is not a rounding curiosity:

    alert budget   ranked by probability      ranked by margin
    0.05%          16 caught,  8.0% prec      47 caught, 23.5% prec
    0.10%          37 caught                  60 caught
    PR-AUC         0.0459                     0.0655

Same trees, same weights, no retraining. The tighter the alert budget — and a real AML team
runs a tight one — the more the sigmoid costs. These tests pin the fix so nobody puts the
saturating scale back.
"""
import math

import numpy as np
import pytest

from fincrime_core.scoring.calibration import Calibrator, MarginRanker


def test_the_probability_saturates_and_the_margin_does_not():
    """
    The premise, stated as arithmetic so it cannot be argued with. This is not a property of
    our model — it is a property of float64, and every gradient-boosted classifier trained
    on a rare positive with a class weight walks into it.
    """
    margins = np.array([36.0, 40.0, 120.0, 338.0])

    probabilities = 1.0 / (1.0 + np.exp(-margins))
    assert len(np.unique(probabilities)) < len(margins), (
        "sigmoid was supposed to collapse these — if it no longer does, the numbers in this "
        "file are stale, not the reasoning")
    assert probabilities[-1] == 1.0

    assert len(np.unique(margins)) == len(margins)


def test_the_ranker_separates_what_the_sigmoid_merged():
    """The queue's top rows are the ones that matter; they must not be ordered by nothing."""
    reference = np.random.default_rng(0).normal(-8, 6, size=50_000)
    ranker = MarginRanker.fit(reference)

    # Four transactions the sigmoid cannot tell apart.
    saturated = [36.74, 90.0, 200.0, 338.43]
    assert len({1.0 / (1.0 + math.exp(-m)) for m in saturated}) == 1

    ranks = [ranker.predict_one(m) for m in saturated]
    assert ranks == sorted(ranks)
    assert len(set(ranks)) == len(ranks), "the ranker rebuilt the tie it exists to remove"


def test_the_ranker_is_bounded_because_it_is_blended_with_the_rules():
    reference = np.random.default_rng(1).normal(-8, 6, size=10_000)
    ranker = MarginRanker.fit(reference)
    for margin in (-1e6, -20.0, 0.0, 50.0, 1e6):
        assert 0.0 <= ranker.predict_one(margin) <= 1.0


def test_the_ranker_keeps_ranking_past_anything_it_has_seen():
    """
    np.interp clamps: on its own, every margin above the grid's last point comes back as
    exactly 1.0. That is the original tie, rebuilt one layer up — and rebuilt at the top,
    which is the only place it does real damage, because those are the rows an analyst opens
    first. A transaction more extreme than anything in validation is not a reason to stop
    ranking. It is the reason to rank.
    """
    ranker = MarginRanker.fit(np.linspace(-20.0, 20.0, 10_000))

    beyond = [20.0, 25.0, 60.0, 300.0]
    ranks = [ranker.predict_one(m) for m in beyond]

    assert ranks == sorted(ranks)
    assert len(set(ranks)) == len(ranks), "clamped again — the top of the queue is unordered"
    assert all(r < 1.0 for r in ranks), "the score is blended with the rules; it must stay bounded"

    # Mirrored below, so the map is monotone over the whole line and not only over the
    # half that happens to matter.
    assert ranker.predict_one(-300.0) < ranker.predict_one(-60.0) < ranker.predict_one(-20.0)
    assert ranker.predict_one(-1e9) >= 0.0


def test_the_block_rate_is_measured_on_validation_not_on_the_extrapolation():
    """
    The two questions look alike and are not. RANKING wants the smooth tail — that is why
    it exists. The SAFETY CHECK wants the empirical one: a threshold sitting above every
    margin validation ever produced blocks nothing, and the extrapolated tail would report
    it as blocking ~0.1%. That is the guard going blind in exactly the case it exists for.
    """
    ranker = MarginRanker.fit(np.linspace(-20.0, 20.0, 10_000))

    assert ranker.predict_one(1000.0) > 0.99          # still ranked...
    assert ranker.block_rate(1000.0) == 0.0           # ...and still blocks nobody.


def test_the_ranker_is_interpolated_not_stepped():
    """
    np.interp, not searchsorted. A step function over a quantile grid puts every margin in
    the top cell at the same value — which is the ORIGINAL bug, rebuilt one layer up. With
    10,000 grid points and 4.8M validation rows, that top cell would hold ~480 transactions:
    the exact rows an analyst opens first.
    """
    ranker = MarginRanker.fit(np.linspace(-20, 20, 10_000))
    a, b = ranker.predict_one(19.990), ranker.predict_one(19.995)
    assert a < b, "two margins inside one grid cell must still separate"


def test_the_bundle_knows_what_its_own_threshold_would_block():
    """
    This platform has twice shipped a threshold that could not fire, and twice found out by
    scoring the dataset afterwards. The reference distribution travels in the bundle now, so
    the question is answerable before a single request arrives.
    """
    reference = np.random.default_rng(2).normal(0, 1, size=100_000)
    ranker = MarginRanker.fit(reference)

    assert ranker.block_rate(ranker.predict_one(0.0) * 0 + 1e9) == pytest.approx(0.0, abs=1e-6)
    assert ranker.block_rate(-1e9) == pytest.approx(1.0, abs=1e-6)
    # ~2.3% of a standard normal lies above 2 sigma.
    assert ranker.block_rate(2.0) == pytest.approx(0.023, abs=0.005)


def test_a_calibrated_probability_ties_and_that_is_why_it_decides_nothing():
    """
    The complement of the above, and the reason `model_score` is display-only.

    Isotonic regression is monotone but NOT strictly monotone — it is a step function, and
    with few positives it collapses hard. On the imported model it kept 81 distinct values
    over the whole of [0,1], and its F1-optimal threshold landed on the ceiling: the top bin
    was `{probability == 1.0}`, a single float. It still blocked, so nothing looked broken —
    but the boundary had no resolution left and the block rate could not be tuned at all.
    """
    y = np.array([0] * 90 + [1] * 10)
    score = np.concatenate([np.linspace(0.0, 0.4, 90), np.linspace(0.5, 0.9, 10)])
    calibrator = Calibrator(negative_rate=1.0).fit(y, score)

    calibrated = calibrator(score)
    assert len(np.unique(calibrated)) < len(np.unique(score)), (
        "isotonic is a step function; if it stopped tying, it stopped being isotonic")

    # Monotone, though — which is the whole reason it is safe to SHOW.
    assert np.all(np.diff(calibrated) >= 0)
