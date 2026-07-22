from __future__ import annotations

import warnings

import pandas as pd
from sklearn.metrics import roc_auc_score

# Direct label leak — NEVER a feature.
LABEL_LEAKING_COLUMNS = {"fraud_type"}

# High-cardinality identifiers — safe as PIT groupby keys (expanding/as-of),
# but NEVER as full-dataset target-encoded features.
NEVER_TARGET_ENCODE = {
    "transaction_id", "device_hash", "ip_address",
    "sender_account", "receiver_account",
}


class LeakageError(ValueError):
    pass


def assert_no_label_leak(feature_columns) -> None:
    """Raise if any chosen feature is a known label-leaking column."""
    banned = set(feature_columns) & LABEL_LEAKING_COLUMNS
    if banned:
        raise LeakageError(
            f"Label-leaking column(s) used as features: {sorted(banned)}. "
            f"`fraud_type` is an outcome (populated only when is_fraud=1), not a predictor."
        )
    risky = set(feature_columns) & NEVER_TARGET_ENCODE
    if risky:
        warnings.warn(
            f"Raw identifier(s) {sorted(risky)} in feature set. These are safe only "
            f"as point-in-time groupby keys — never full-dataset target-encode them.",
            stacklevel=2,
        )


def audit_target_encoding(df: pd.DataFrame, key: str, label: str = "is_fraud",
                          time_col: str = "timestamp", smoothing: int = 50,
                          gap_threshold: float = 0.15) -> dict:
    """
    Compare honest (train-only) vs leaky (full-data) target-encoding AUC for a
    key on a temporal split. A large gap with low honest AUC = leakage-only signal.
    Returns a dict; sets result["leaky"]=True when that pattern is detected.
    """
    d = df[[key, label, time_col]].copy()
    d[time_col] = pd.to_datetime(d[time_col], errors="coerce")
    d = d.sort_values(time_col).reset_index(drop=True)
    split = int(len(d) * 0.8)
    train, test = d.iloc[:split], d.iloc[split:]
    yt = test[label].astype(int).values

    prior = train[label].mean()
    st = train.groupby(key)[label].agg(["sum", "count"])
    hon = (st["sum"] + prior * smoothing) / (st["count"] + smoothing)
    hon_auc = _safe_auc(yt, test[key].map(hon).fillna(prior))

    fprior = d[label].mean()
    sf = d.groupby(key)[label].agg(["sum", "count"])
    leak = (sf["sum"] + fprior * smoothing) / (sf["count"] + smoothing)
    leak_auc = _safe_auc(yt, test[key].map(leak).fillna(fprior))

    # Two leakage signatures:
    #  (a) big honest→leaky gap with low honest AUC = identifier target-encoding leak
    #  (b) near-perfect HONEST AUC (>=0.95) = the "feature" is (or encodes) the label
    te_leak = (leak_auc - hon_auc) > gap_threshold and hon_auc < 0.6
    label_leak = hon_auc >= 0.95
    return {"key": key, "honest_auc": hon_auc, "leaky_auc": leak_auc,
            "gap": leak_auc - hon_auc, "leaky": bool(te_leak or label_leak)}


def _safe_auc(y_true, score) -> float:
    score = pd.Series(score)
    if score.nunique() < 2:
        return 0.5
    try:
        return float(roc_auc_score(y_true, score))
    except Exception:
        return 0.5
