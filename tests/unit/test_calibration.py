"""
Downsampling + calibration: the two halves that make training scale WITHOUT lying.

Downsampling negatives is what lets this train on the full dataset — peak memory follows
what is kept, not what exists. But it tells the model laundering is far more common than
it is, so every probability comes out inflated by roughly 1/rate. Calibration is not a
polish step here; without it the fitted threshold is a probability from a population
that does not exist, and the decision layer we just repaired breaks again.
"""
import numpy as np
import pytest

from fincrime_core.scoring.calibration import Calibrator, sample_weights
from ml.evaluation.metrics import fraud_metrics


def test_a_kept_negative_stands_for_the_ones_that_were_dropped():
    y = np.array([1, 0, 1, 0])
    w = sample_weights(y, negative_rate=0.05)
    assert list(w) == [1.0, 20.0, 1.0, 20.0], "1 in 20 negatives survived; each stands for 20"


def test_no_downsampling_means_no_reweighting():
    w = sample_weights(np.array([1, 0, 1]), negative_rate=1.0)
    assert list(w) == [1.0, 1.0, 1.0]


def test_an_impossible_rate_is_rejected():
    for bad in (0.0, -0.1, 1.5):
        with pytest.raises(ValueError, match="negative_rate"):
            sample_weights(np.array([1, 0]), negative_rate=bad)


@pytest.fixture
def downsampled():
    """
    A population at a 1% base rate, with the negatives thinned to 1-in-20 — and scores
    that are already honest probabilities on the TRUE population, so we know exactly what
    a correct calibrator must return.
    """
    rng = np.random.default_rng(0)
    n = 40_000
    true_p = rng.uniform(0.0, 0.04, size=n)      # true P(fraud), ~2% on average
    y = (rng.random(n) < true_p).astype(int)

    rate = 0.05
    keep = (y == 1) | (rng.random(n) < rate)
    return y[keep], true_p[keep], rate


def test_calibration_recovers_the_true_probability_despite_the_downsampling(downsampled):
    """
    The model is handed scores that ARE the true probabilities, then trained on a frame
    where negatives were thinned 20x. A calibrator that ignores the sampling would push
    those probabilities up by roughly 20x. Weighted back to the population, it must
    return them roughly unchanged.
    """
    y, true_p, rate = downsampled

    honest = Calibrator(negative_rate=rate).fit(y, true_p)
    naive = Calibrator(negative_rate=1.0).fit(y, true_p)     # forgets the sampling

    grid = np.array([0.005, 0.01, 0.02, 0.03])
    recovered = honest(grid)
    inflated = naive(grid)

    assert np.allclose(recovered, grid, atol=0.01), \
        f"calibrated probabilities should track the truth, got {recovered}"
    # And the naive one is wrong in the direction that matters: it cries wolf.
    assert (inflated > recovered + 0.05).all(), \
        f"ignoring the sampling must inflate, got {inflated} vs {recovered}"


def test_calibration_is_monotone():
    """A higher score may never mean a lower probability — the one assumption isotonic
    makes, and the only one this data supports."""
    rng = np.random.default_rng(1)
    scores = rng.random(5_000)
    y = (rng.random(5_000) < scores * 0.1).astype(int)

    calibrated = Calibrator(negative_rate=1.0).fit(y, scores)(np.sort(scores))
    assert (np.diff(calibrated) >= -1e-9).all()


def test_weighted_metrics_undo_the_precision_inflation(downsampled):
    """
    Precision on a downsampled frame describes a world with 20x more fraud in it. Left
    unweighted it flatters the model — exactly the kind of number this project keeps
    finding and killing.
    """
    y, true_p, rate = downsampled
    weights = sample_weights(y, rate)

    naive = fraud_metrics(y, true_p)
    honest = fraud_metrics(y, true_p, sample_weight=weights)

    assert naive.base_rate > 5 * honest.base_rate, "the sampled frame looks far dirtier"
    assert naive.precision_at_k > honest.precision_at_k, "unweighted precision is inflated"
    # Ranking is unaffected by how many negatives we kept — only precision-shaped numbers move.
    assert abs(naive.roc_auc - honest.roc_auc) < 0.02


def test_unweighted_metrics_are_unchanged():
    """The default path must behave exactly as before, or every past number is suspect."""
    rng = np.random.default_rng(2)
    y = (rng.random(2_000) < 0.05).astype(int)
    scores = rng.random(2_000)

    default = fraud_metrics(y, scores)
    ones = fraud_metrics(y, scores, sample_weight=np.ones(len(y)))

    assert default.pr_auc == pytest.approx(ones.pr_auc)
    assert default.base_rate == pytest.approx(ones.base_rate)
    assert default.recall_at_fpr == pytest.approx(ones.recall_at_fpr)


def test_minority_f1_must_be_weighted_on_a_downsampled_frame():
    """
    The metric the IBM AML benchmark is quoted in, and the one that lied.

    F1 is built from PRECISION, and precision is what a thinned negative class inflates.
    A model was reported at minority-F1 0.617 this way — apparently beating GIN (0.385)
    and GIN+EU (0.549). Weighted back to the true class balance it was 0.185, BELOW the
    tabular MLP baseline. Nothing raised: a number that looks too good is still a number.
    """
    from ml.evaluation.metrics import minority_f1

    rng = np.random.default_rng(0)
    n = 200_000
    true_p = rng.beta(0.5, 3, size=n) * 0.02
    y = (rng.random(n) < true_p).astype(int)
    score = true_p + rng.normal(0, 0.002, n)
    threshold = float(np.quantile(score, 0.995))

    honest = minority_f1(y, score, threshold)          # the whole population

    rate = 0.05
    keep = (y == 1) | (rng.random(n) < rate)
    ys, ss = y[keep], score[keep]

    inflated = minority_f1(ys, ss, threshold)
    corrected = minority_f1(ys, ss, threshold, sample_weight=sample_weights(ys, rate))

    assert inflated > 1.5 * honest, "the bug must reproduce, or this test guards nothing"
    assert abs(corrected - honest) < 0.01 * max(honest, 1e-9) + 0.005, \
        f"weighted F1 should track the population: {corrected} vs {honest}"


def test_the_trainer_weights_every_f1_it_reports():
    """A weighted metric that the trainer calls unweighted is a metric that lies."""
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "ml" / "aml" / "train_gbm.py").read_text()
    for call in ("best_minority_f1(yva.to_numpy(), p_val, sample_weight=w_val)",
                 "minority_f1(yte.to_numpy(), p_test, f1_thr, sample_weight=w_test)"):
        assert call in source, f"unweighted F1 call site: {call}"
