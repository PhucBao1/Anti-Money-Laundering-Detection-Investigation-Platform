"""
Honest fraud-detection metrics.

Fraud is heavily imbalanced (~0.1% positive here), so ACCURACY and even ROC-AUC
are misleading:
  - a trivial "always legit" model scores ~99.9% accuracy;
  - ROC-AUC can look "okay" (0.6-0.7) while the model is useless at the
    operating point (it never surfaces fraud in the top-k it can act on).

Report PR-AUC (a.k.a. average precision) and top-k precision/recall against
the base rate instead. These are the numbers an ops team actually lives with.

SAMPLE WEIGHTS ARE NOT A NICETY
-------------------------------
Every function here takes `sample_weight`, and on a downsampled evaluation frame it is
mandatory. Training keeps every laundering row and thins the negatives (see
ml/aml/gold_source), so the frame in front of these functions has far more fraud in it
than the world does. Weights put the world back: each retained negative stands for
1/negative_rate of the ones that were dropped.

Skip them and every PRECISION-shaped number is inflated by roughly 1/rate. That is not
hypothetical — see minority_f1.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score


@dataclass
class FraudMetrics:
    n: int
    base_rate: float          # fraction of positives in y_true
    roc_auc: float
    pr_auc: float             # average precision — the headline metric here
    precision_at_k: float     # precision within the top-k highest-scored
    recall_at_k: float        # recall within the top-k
    lift_at_k: float          # precision_at_k / base_rate  (1.0 == no better than random)
    recall_at_fpr: float      # recall achievable at a fixed false-positive rate
    k: int
    k_frac: float
    fpr_target: float

    def as_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        return (
            f"n={self.n:,}  base_rate={self.base_rate:.3%}\n"
            f"  PR-AUC (avg precision) : {self.pr_auc:.4f}   "
            f"(random baseline = base_rate = {self.base_rate:.4f})\n"
            f"  ROC-AUC                : {self.roc_auc:.4f}\n"
            f"  precision@top{self.k_frac:.0%} (k={self.k}) : {self.precision_at_k:.4f}  "
            f"(lift {self.lift_at_k:.2f}x over base rate)\n"
            f"  recall@top{self.k_frac:.0%}    : {self.recall_at_k:.4f}\n"
            f"  recall@{self.fpr_target:.0%}FPR : {self.recall_at_fpr:.4f}"
        )


def _precision_recall_at_k(y_true, y_score, k_frac, weight):
    """
    Top-k by SCORE, but k and the counts are measured in population weight.

    Under negative downsampling each retained negative stands for 1/rate of them, so an
    unweighted precision@1% counts a review queue that does not exist: the alerts an
    analyst really has to wade through are the ones in the true population. Unweighted,
    precision comes out inflated by roughly 1/rate — a flattering number that would not
    survive contact with production.
    """
    order = np.argsort(y_score)[::-1]
    yt = np.asarray(y_true)[order]
    w = weight[order]

    cumulative = np.cumsum(w)
    budget = k_frac * cumulative[-1]
    k = int(np.searchsorted(cumulative, budget, side="right")) + 1
    k = min(max(k, 1), len(yt))

    top_w, top_y = w[:k], yt[:k]
    flagged = float(top_w.sum())
    hits = float(top_w[top_y == 1].sum())
    total_pos = float(w[yt == 1].sum())

    precision = hits / flagged if flagged > 0 else 0.0
    recall = hits / total_pos if total_pos > 0 else 0.0
    return precision, recall, k


def _recall_at_fpr(y_true, y_score, fpr_target, weight):
    y_true = np.asarray(y_true)
    order = np.argsort(y_score)[::-1]
    yt = y_true[order]
    w = weight[order]

    n_neg = float(w[yt == 0].sum())
    n_pos = float(w[yt == 1].sum())
    if n_neg == 0 or n_pos == 0:
        return 0.0
    fp = np.cumsum(np.where(yt == 0, w, 0.0))
    tp = np.cumsum(np.where(yt == 1, w, 0.0))
    idx = int(np.searchsorted(fp, fpr_target * n_neg, side="right"))
    if idx == 0:
        return 0.0
    return float(tp[idx - 1] / n_pos)


def minority_f1(y_true, y_score, threshold: float, sample_weight=None) -> float:
    """
    F1 of the POSITIVE (minority) class at a given threshold.

    `sample_weight` is NOT optional on a downsampled evaluation frame, and forgetting it
    here produced a false result in this repo. F1 is built from PRECISION, and precision
    is exactly the quantity a thinned negative class inflates: at `negative_rate = 0.05`
    the false positives are undercounted twenty-fold, so precision — and F1 with it —
    comes out roughly twenty times too flattering.

    Concretely: a model was reported at minority-F1 = 0.617 this way, apparently beating
    the published GIN (0.385) and GIN+EU (0.549) benchmarks. The honest figure, on the
    true class balance, was 0.185 — BELOW the tabular MLP baseline. Nothing raised,
    because a number that looks too good is still a number.
    """
    y_true = np.asarray(y_true).astype(int)
    pred = np.asarray(y_score) >= threshold
    w = (np.ones(len(y_true)) if sample_weight is None
         else np.asarray(sample_weight, dtype=float))

    tp = float(w[(y_true == 1) & pred].sum())
    fp = float(w[(y_true == 0) & pred].sum())
    fn = float(w[(y_true == 1) & ~pred].sum())
    if tp == 0:
        return 0.0
    precision, recall = tp / (tp + fp), tp / (tp + fn)
    return 2 * precision * recall / (precision + recall)


def best_minority_f1(y_true, y_score, n_thresholds: int = 200, sample_weight=None):
    """
    Best achievable minority-class F1 over all thresholds, and where it occurs.

    This is the metric the IBM AML benchmark (NeurIPS 2023) reports, so it is what to
    compare against their published numbers (HI-Medium: MLP-tabular ~24%, GIN 38.5%,
    GIN+EU 54.9%, PNA 68.1%). Two things make a figure comparable to those:

      * `sample_weight` — without it, on a downsampled frame, both the F1 AND the
        threshold it picks are computed against a population that does not exist;
      * an honest threshold — this one is chosen on the same data it scores, so it is
        optimistic by construction. Pick it on val, report F1 on test.
    """
    y_score = np.asarray(y_score, dtype=float)
    grid = np.quantile(y_score, np.linspace(0.5, 0.99999, n_thresholds))
    scored = [(minority_f1(y_true, y_score, t, sample_weight), float(t))
              for t in np.unique(grid)]
    best_f1, best_t = max(scored)
    return best_f1, best_t


def fraud_metrics(y_true, y_score, k_frac: float = 0.01, fpr_target: float = 0.01,
                  sample_weight=None) -> FraudMetrics:
    """
    Compute the honest metric bundle. y_score = P(fraud).

    `sample_weight` reweights a downsampled evaluation set back to the population the
    model will meet (see ml/aml/calibration.sample_weights). Without it, every
    precision-shaped number here — precision@k, PR-AUC, lift, and the base rate they are
    all compared against — describes a world with far more fraud in it than exists.
    Ranking-only measures (ROC-AUC, recall@k) barely move; precision is the one that
    lies. Omit it and the behaviour is exactly as before.
    """
    y_true = np.asarray(y_true).astype(int)
    y_score = np.asarray(y_score, dtype=float)
    weight = (np.ones(len(y_true)) if sample_weight is None
              else np.asarray(sample_weight, dtype=float))

    base_rate = float(weight[y_true == 1].sum() / weight.sum())
    precision_k, recall_k, k = _precision_recall_at_k(y_true, y_score, k_frac, weight)
    return FraudMetrics(
        n=len(y_true),
        base_rate=base_rate,
        roc_auc=float(roc_auc_score(y_true, y_score, sample_weight=weight)),
        pr_auc=float(average_precision_score(y_true, y_score, sample_weight=weight)),
        precision_at_k=precision_k,
        recall_at_k=recall_k,
        lift_at_k=(precision_k / base_rate) if base_rate > 0 else 0.0,
        recall_at_fpr=_recall_at_fpr(y_true, y_score, fpr_target, weight),
        k=k,
        k_frac=k_frac,
        fpr_target=fpr_target,
    )
