"""Train a tiny stand-in model on synthetic rows, so a fresh clone can run end to end.

It satisfies the serving contract (27 features, calibrator, margin ranker) and nothing
more. Its scores mean nothing about money laundering: never measure, register or deploy it.

    python tools/make_dev_model.py --out artifacts/aml_lgbm.pkl
"""
from __future__ import annotations

import argparse
from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd

from fincrime_core.features.aml import CATEGORICAL_COLUMNS, FEATURE_COLUMNS
from fincrime_core.scoring.calibration import Calibrator, MarginRanker

BLOCK_RATE = 0.01
CURRENCIES = ["Australian Dollar", "Bitcoin", "Brazil Real", "Canadian Dollar", "Euro",
              "Mexican Peso", "Ruble", "Rupee", "Saudi Riyal", "Shekel", "Swiss Franc",
              "UK Pound", "US Dollar", "Yen", "Yuan"]
FORMATS = ["ACH", "Bitcoin", "Cash", "Cheque", "Credit Card", "Reinvestment", "Wire"]


def synthetic_frame(rows: int, seed: int) -> tuple[pd.DataFrame, np.ndarray]:
    """Rows with plausible ranges; the label rises with fan-out and cross-bank volume."""
    rng = np.random.default_rng(seed)
    frame = pd.DataFrame({c: rng.gamma(1.0, 2.0, rows) for c in FEATURE_COLUMNS})
    frame["log_paid"] = rng.normal(8, 2, rows).clip(0)
    frame["log_recv"] = frame["log_paid"]
    frame["amt_ratio"] = 1.0
    for column in ("same_currency", "cross_bank", "self_loop"):
        frame[column] = rng.integers(0, 2, rows)
    frame["hour"] = rng.integers(0, 24, rows)
    frame["dow"] = rng.integers(0, 7, rows)
    frame["recv_currency_c"] = rng.integers(0, len(CURRENCIES), rows)
    frame["pay_currency_c"] = rng.integers(0, len(CURRENCIES), rows)
    frame["pay_format_c"] = rng.integers(0, len(FORMATS), rows)
    risk = (0.25 * frame["distinct_receivers_1h"] + 0.15 * frame["src_outdeg"]
            + 0.10 * frame["distinct_banks_1h"] + rng.normal(0, 0.5, rows))
    return frame, (risk > np.quantile(risk, 0.97)).astype(int)


def build_bundle(rows: int = 20_000, seed: int = 7) -> dict:
    train_x, train_y = synthetic_frame(rows, seed)
    val_x, val_y = synthetic_frame(rows, seed + 1)
    model = lgb.LGBMClassifier(n_estimators=60, num_leaves=15, random_state=seed, verbose=-1)
    model.fit(train_x, train_y, categorical_feature=CATEGORICAL_COLUMNS)

    margins = model.predict(val_x, raw_score=True)
    calibrator = Calibrator().fit(val_y, model.predict_proba(val_x)[:, 1])
    threshold = float(np.quantile(margins, 1 - BLOCK_RATE))
    return {
        "model": model,
        "calibrator": calibrator,
        "margin_ranker": MarginRanker.fit(margins),
        "margin_threshold": threshold,
        "threshold": threshold,
        "encoders": {"recv_currency": {c: i for i, c in enumerate(CURRENCIES)},
                     "pay_currency": {c: i for i, c in enumerate(CURRENCIES)},
                     "pay_format": {f: i for i, f in enumerate(FORMATS)}},
        "feature_columns": list(FEATURE_COLUMNS),
        "dev_model": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="artifacts/aml_lgbm.pkl", type=Path)
    parser.add_argument("--force", action="store_true", help="overwrite an existing model")
    args = parser.parse_args()
    if args.out.exists() and not args.force:
        raise SystemExit(f"{args.out} exists; pass --force to replace it")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(build_bundle(), args.out)
    print(f"wrote stand-in model to {args.out}")


if __name__ == "__main__":
    main()
