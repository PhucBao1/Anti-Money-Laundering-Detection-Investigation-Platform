"""
Statistical A/B testing for fraud model comparison.

Compares Production model scores vs Shadow (Staging) model scores using:
  - Mann-Whitney U test  : non-parametric, does not assume normality
  - Cohen's d            : effect size (how meaningful the difference is)

Decision rule: PROMOTE only when p-value < 0.05 AND effect_size >= MIN_DETECTABLE_EFFECT.

Usage:
    from ml.evaluation.ab_test_analyzer import compare_models, load_scores_from_kafka

    result = compare_models(production_scores, shadow_scores)
    print(result)
    # {"recommendation": "PROMOTE", "p_value": 0.012, "effect_size": 0.008, ...}
"""

from __future__ import annotations

import json
import math

import numpy as np
from scipy.stats import mannwhitneyu

# Minimum AUC improvement to consider meaningful (0.5% absolute)
MIN_DETECTABLE_EFFECT = 0.005
# Significance level
ALPHA = 0.05


def cohens_d(group_a: list[float], group_b: list[float]) -> float:
    """
    Cohen's d effect size: (mean_a - mean_b) / pooled_std.
    Positive = group_a scores higher than group_b.
    """
    n_a, n_b = len(group_a), len(group_b)
    if n_a < 2 or n_b < 2:
        return 0.0

    mean_a, mean_b = np.mean(group_a), np.mean(group_b)
    var_a,  var_b  = np.var(group_a, ddof=1), np.var(group_b, ddof=1)

    pooled_std = math.sqrt(((n_a - 1) * var_a + (n_b - 1) * var_b) / (n_a + n_b - 2))
    if pooled_std == 0:
        return 0.0

    return float((mean_a - mean_b) / pooled_std)


def required_sample_size(
    effect_size: float = MIN_DETECTABLE_EFFECT,
    alpha:       float = ALPHA,
    power:       float = 0.80,
) -> int:
    """
    Approximate minimum sample size per group using normal approximation.
    Based on: n = (z_alpha + z_beta)^2 * 2 * sigma^2 / delta^2
    Assumes sigma ≈ 0.5 (fraud score std dev for balanced sets).
    """
    from scipy.stats import norm
    z_alpha = norm.ppf(1 - alpha / 2)
    z_beta  = norm.ppf(power)
    sigma   = 0.5  # approximate std dev of fraud scores
    n = ((z_alpha + z_beta) ** 2 * 2 * sigma ** 2) / (effect_size ** 2)
    return int(math.ceil(n))


def compare_models(
    production_scores: list[float],
    shadow_scores:     list[float],
    min_effect:        float = MIN_DETECTABLE_EFFECT,
    alpha:             float = ALPHA,
) -> dict:
    """
    Compare shadow model vs production model using Mann-Whitney U test.

    Args:
        production_scores : list of fraud risk scores from Production model
        shadow_scores     : list of fraud risk scores from Shadow (Staging) model
        min_effect        : minimum Cohen's d to recommend promotion (default 0.005)
        alpha             : significance level (default 0.05)

    Returns:
        {
          "recommendation"     : "PROMOTE" | "REJECT" | "INSUFFICIENT_DATA",
          "p_value"            : float,
          "effect_size"        : float (Cohen's d),
          "shadow_mean"        : float,
          "production_mean"    : float,
          "sample_size"        : {"production": int, "shadow": int},
          "min_required_n"     : int,
          "reason"             : str,
        }
    """
    n_prod   = len(production_scores)
    n_shadow = len(shadow_scores)
    min_n    = required_sample_size(min_effect, alpha)

    if n_prod < min_n or n_shadow < min_n:
        return {
            "recommendation":  "INSUFFICIENT_DATA",
            "p_value":         None,
            "effect_size":     None,
            "shadow_mean":     float(np.mean(shadow_scores))     if shadow_scores else None,
            "production_mean": float(np.mean(production_scores)) if production_scores else None,
            "sample_size":     {"production": n_prod, "shadow": n_shadow},
            "min_required_n":  min_n,
            "reason":          f"Need at least {min_n} samples per group (got prod={n_prod}, shadow={n_shadow})",
        }

    # Mann-Whitney U: tests if shadow scores are stochastically greater than production
    # alternative="greater" → shadow is better (higher separation = more fraud detected early)
    stat, p_value   = mannwhitneyu(shadow_scores, production_scores, alternative="greater")
    effect_size     = cohens_d(shadow_scores, production_scores)

    shadow_mean     = float(np.mean(shadow_scores))
    production_mean = float(np.mean(production_scores))

    if p_value < alpha and effect_size >= min_effect:
        recommendation = "PROMOTE"
        reason = (
            f"Shadow model is statistically better: p={p_value:.4f} < {alpha}, "
            f"Cohen's d={effect_size:.4f} >= {min_effect}"
        )
    elif p_value >= alpha:
        recommendation = "REJECT"
        reason = f"Not statistically significant: p={p_value:.4f} >= {alpha}"
    else:
        recommendation = "REJECT"
        reason = (
            f"Effect size too small: Cohen's d={effect_size:.4f} < {min_effect} "
            f"(p={p_value:.4f} is significant but practical improvement too low)"
        )

    return {
        "recommendation":  recommendation,
        "p_value":         round(p_value,     6),
        "effect_size":     round(effect_size, 6),
        "shadow_mean":     round(shadow_mean,     4),
        "production_mean": round(production_mean, 4),
        "sample_size":     {"production": n_prod, "shadow": n_shadow},
        "min_required_n":  min_n,
        "reason":          reason,
    }


def load_scores_from_kafka(
    bootstrap_servers: str,
    topic:             str,
    group_id:          str = "ab_test_analyzer",
    max_messages:      int = 10_000,
    timeout_seconds:   float = 30.0,
) -> tuple[list[float], list[float]]:
    """
    Read from fraud.shadow Kafka topic and split into production vs shadow scores.

    Messages are expected in format:
        {"transaction_id": "...", "shadow_score": 0.72, "event_type": "shadow"}

    For production scores, reads from fraud_alerts topic (audit events).
    Returns (production_scores, shadow_scores).
    """
    from confluent_kafka import Consumer, KafkaException

    consumer = Consumer({
        "bootstrap.servers": bootstrap_servers,
        "group.id":          group_id,
        "auto.offset.reset": "earliest",
    })
    consumer.subscribe([topic])

    shadow_scores = []
    try:
        import time
        deadline = time.time() + timeout_seconds
        while len(shadow_scores) < max_messages and time.time() < deadline:
            msg = consumer.poll(timeout=1.0)
            if msg is None:
                continue
            if msg.error():
                raise KafkaException(msg.error())
            payload = json.loads(msg.value().decode("utf-8"))
            if payload.get("event_type") == "shadow":
                shadow_scores.append(float(payload["shadow_score"]))
    finally:
        consumer.close()

    # Production scores placeholder — in practice read from fraud_alerts topic
    production_scores = []

    return production_scores, shadow_scores


if __name__ == "__main__":
    import random
    random.seed(42)

    # Demo: shadow model slightly better (higher AUC on fraud cases)
    prod   = [random.betavariate(2, 5) for _ in range(5000)]
    shadow = [random.betavariate(2.2, 4.8) for _ in range(5000)]

    result = compare_models(prod, shadow)
    print(json.dumps(result, indent=2))
