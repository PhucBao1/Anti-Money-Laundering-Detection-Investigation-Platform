"""
Turning a score into a probability you can actually read.
"""
from __future__ import annotations

import numpy as np
from sklearn.isotonic import IsotonicRegression


def sample_weights(y_true, negative_rate: float) -> np.ndarray:
    """
    Weight each row by how many rows of the true population it stands for.

    A positive stands for itself: every laundering row was kept. A retained negative
    stands for 1/negative_rate of them, because that is how many were thrown away for
    each one that survived. With negative_rate = 1 these are all ones and every formula
    below collapses to the unweighted case.
    """
    y_true = np.asarray(y_true).astype(int)
    if not 0 < negative_rate <= 1:
        raise ValueError(f"negative_rate must be in (0, 1], got {negative_rate}")
    return np.where(y_true == 1, 1.0, 1.0 / negative_rate)


class Calibrator:
    """
    Raw model score -> probability on the true population.

    Kept as a small object rather than a bare function so it can be pickled into the
    model bundle and travel with the model it was fitted for. A calibrator applied to a
    different model is worse than none: it is confidently wrong.
    """

    def __init__(self, negative_rate: float = 1.0):
        self.negative_rate = float(negative_rate)
        self._isotonic = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)

    def fit(self, y_true, y_score) -> "Calibrator":
        weights = sample_weights(y_true, self.negative_rate)
        self._isotonic.fit(np.asarray(y_score, dtype=float),
                           np.asarray(y_true).astype(float),
                           sample_weight=weights)
        return self

    def __call__(self, y_score) -> np.ndarray:
        scores = np.asarray(y_score, dtype=float)
        return np.clip(self._isotonic.predict(scores), 0.0, 1.0)

    def predict_one(self, score: float) -> float:
        return float(self(np.array([score]))[0])


class MarginRanker:
    """
    The model's MARGIN -> a percentile of historical risk.

    WHY THE MARGIN AND NOT THE PROBABILITY
    --------------------------------------
    `predict_proba` puts the summed leaf values through a sigmoid. Trained with a class
    weight on a 0.1% positive rate, that sum routinely passes 37 — and sigmoid(37) rounds
    to exactly 1.0 in float64. Measured on 400,000 real gold rows: 1,097 of them came back
    with probability 1.0. Not 1.0-ish. The same float.

    Those 1,097 rows hold ONE distinct probability and 931 distinct margins, spanning a
    logit range of 36.7 to 338.4. The sigmoid did not compress that range, it DELETED it —
    and it deleted it exactly where the decision boundary sits.

    The cost is not theoretical. Ranking the same 400,000 rows two ways:

        alert budget   by probability            by margin
        0.05%          16 caught,  8.0% prec     47 caught, 23.5% prec
        0.10%          37 caught                 60 caught
        PR-AUC         0.0459                    0.0655

    The tighter the alert budget, the more it costs — and a real AML team runs a tight
    budget. At 0.05% the probability finds one in three of what the model already knew.
    Same trees, same weights, no retraining: the signal was there and the sigmoid ate it.

    WHY A GRID AND NOT A FORMULA
    ----------------------------
    The margin is unbounded (it reached 338), and a risk score has to be bounded — it is
    blended with the rule score and shown to a human. Squashing it with another sigmoid
    just re-introduces the saturation. So the margin is placed against the distribution it
    came from: `grid` is the margin's quantiles on VAL, and a score is where a transaction
    falls among them. That is bounded, monotone, and it is the sentence an analyst wants:
    "this is in the top 0.03% of anything we have seen".

    np.interp, not searchsorted: interpolation is CONTINUOUS between grid points, so two
    margins in the same cell still separate. A step function here would rebuild the very
    tie this class exists to remove.

    AND THE TAILS ARE NOT CLIPPED
    -----------------------------
    np.interp on its own clamps: everything above the grid's last point returns exactly 1.0.
    That is the same tie again — rebuilt at the top, which is the ONLY place it does real
    damage, because those are the rows an analyst opens first. A transaction more extreme
    than anything in validation is not a reason to stop ranking; it is the reason to rank.

    So the grid occupies [TAIL, 1 - TAIL] and each tail gets a strictly increasing curve
    that approaches its bound without reaching it. Bounded, continuous at the joins, and
    tie-free over the whole real line.
    """

    TAIL = 1e-3

    def __init__(self, grid: np.ndarray):
        self._grid = np.asarray(grid, dtype=np.float64)
        if self._grid.ndim != 1 or len(self._grid) < 2:
            raise ValueError("the margin grid must be a 1-D array of at least 2 quantiles")
        if np.any(np.diff(self._grid) < 0):
            raise ValueError("the margin grid must be non-decreasing")

        self._pct = np.linspace(self.TAIL, 1.0 - self.TAIL, len(self._grid))
        self._lo, self._hi = float(self._grid[0]), float(self._grid[-1])

        # How far beyond the observed range counts as "much further": the width of the top
        # 1% of validation. Never zero — a degenerate grid would otherwise divide by it.
        spread = self._hi - float(np.quantile(self._grid, 0.99))
        self._scale = max(spread, (self._hi - self._lo) / 100.0, 1e-6)

    @classmethod
    def fit(cls, margins, size: int = 10_000) -> "MarginRanker":
        """
        Quantiles of the margin on a held-out split.

        VAL, never TRAIN: the model is overconfident on rows it has already seen, so a grid
        built on TRAIN would place live traffic too low and quietly shrink the alert queue.
        """
        margins = np.asarray(margins, dtype=np.float64)
        return cls(np.quantile(margins, np.linspace(0.0, 1.0, size)))

    def __call__(self, margins) -> np.ndarray:
        m = np.asarray(margins, dtype=np.float64)
        out = np.interp(m, self._grid, self._pct)

        # Above everything validation ever saw: still climbing, never arriving.
        #
        # HYPERBOLIC, not exponential — and that is not a taste. `1 - TAIL*exp(-d/scale)`
        # was the obvious curve and it walked straight back into the bug this class exists
        # to fix: at d/scale = 700 the exponential underflows, `1 - 0` is exactly 1.0, and
        # every margin past that point ties again. Further out than before, but the same
        # dead zone, at the same end of the queue.
        #
        # TAIL/(1 + d/scale) decays like 1/d instead. It only reaches the float64 ceiling
        # when d/scale exceeds ~1e13, which no summed leaf value will ever do.
        above = m > self._hi
        if np.any(above):
            d = (m[above] - self._hi) / self._scale
            out[above] = 1.0 - self.TAIL / (1.0 + d)

        # Mirrored below, so the map is monotone over the whole line rather than only over
        # the half that happens to matter.
        below = m < self._lo
        if np.any(below):
            d = (self._lo - m[below]) / self._scale
            out[below] = self.TAIL / (1.0 + d)

        return out

    def predict_one(self, margin: float) -> float:
        return float(self(np.array([float(margin)]))[0])

    def block_rate(self, margin_threshold: float) -> float:
        """
        What fraction of traffic a threshold would stop.

        The bundle carries its own reference distribution, so this is answerable at LOAD
        time, with no data. That matters: this platform has twice shipped a threshold that
        was mathematically incapable of firing (0 blocks in 300,000 rows) and found out
        only by scoring the dataset. Now the bundle can be asked before it serves.

        Measured on the GRID — the empirical validation margins — and deliberately not via
        __call__. __call__ extrapolates past the grid so that live traffic more extreme
        than anything in validation still gets RANKED, and that extrapolation would report
        a threshold sitting above every validation margin as blocking ~0.1% when in truth
        it blocks nothing. The ranking wants the smooth tail; the safety check wants the
        empirical one. Asking the wrong one is how the guard goes blind in exactly the case
        it exists for.
        """
        idx = int(np.searchsorted(self._grid, float(margin_threshold), side="left"))
        return float(1.0 - idx / len(self._grid))