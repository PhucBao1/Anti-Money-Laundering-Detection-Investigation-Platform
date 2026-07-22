"""IBM AML — loading, point-in-time feature engineering, temporal 3-way split.

LEAKAGE DISCIPLINE (why the code looks the way it does)
-------------------------------------------------------
1. Every derived feature uses PRIOR rows only:
       df.groupby("src").cumcount()                       # rows BEFORE this one
       df.groupby("src")["amount_paid"].cumsum() - paid    # excludes this row itself
   The naive `transform("sum")` aggregates the whole account history INCLUDING
   future rows — the exact leak that made the previous dataset score a fake 0.90.
   The frame is sorted by timestamp, so cumulative ops only look backwards, which
   is also all production genuinely knows at scoring time.

2. Categorical codes AND the feature scaler are fitted on TRAIN only, then applied
   to val/test. Fitting either on the full frame leaks the test-period distribution.

3. No target encoding; raw identifiers (src/dst) are graph keys, never features.
   See ml.evaluation.leakage_audit.

4. Temporal 3-way split, past -> future:
       train -> fit
       val   -> early stopping / hyperparameters / decision threshold
       test  -> touched once, for the reported number
   Random splitting, or tuning on test, silently inflates results.

WHY log1p AND StandardScaler (they are not alternatives)
--------------------------------------------------------
Standardisation is affine, x -> (x-mu)/sigma, and skew/kurtosis are INVARIANT
under affine maps. On this data `amount_paid` has skew=757, kurtosis=605_877;
after z-scoring the skew is still 757 and the largest transaction still sits at
z=859 — one point 859 standard deviations out would dominate any gradient.
Only a NONLINEAR map fixes the shape: log1p takes skew 757 -> 0.23. So:
    log1p  fixes the shape (heavy right tail),
    scaler fixes location and scale.
Apply log1p, then standardise. Trees are invariant to both (they split on order),
so the scaler is only used for the linear / GNN path.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler

from libs.schemas.contract import ID_FIELDS
from ml.aml import config as C
from ml.aml.velocity import add_velocity_features

# Nominal (unordered) columns. Their integer codes must be declared to LightGBM as
# `categorical_feature`, else a tree reads "Euro(1) < Yuan(2)" as a real ordering.
CATEGORICAL_SOURCES = ("recv_currency", "pay_currency", "pay_format")
CATEGORICAL_FEATURES = [c + "_c" for c in CATEGORICAL_SOURCES]

# The canonical point-in-time row order, shared with pipelines/spark/gold_features.py
# (which prepends its own time column, "event_time"). Same tuple, same features.
CANONICAL_ORDER = ["timestamp", *ID_FIELDS]


def load_transactions(path=None, nrows: int | None = None,
                      assign_node_ids: bool = True) -> pd.DataFrame:
    """
    Read raw transactions, normalise columns, sort by event time, and assign
    compact integer node ids to `src` / `dst`.

    Prefer `load_window(end_time)` over raw `nrows` — see that function for why
    a row-count slice cannot give a complete time window.
    """
    dtypes = {
        "from_bank": "category", "from_account": "category",
        "to_bank": "category", "to_account": "category",
        "recv_currency": "category", "pay_currency": "category",
        "pay_format": "category",
        "amount_received": "float64", "amount_paid": "float64",
        "is_laundering": "int8",
    }
    df = pd.read_csv(path or C.TRANS_PATH, names=C.RAW_COLUMNS, header=0,
                     nrows=nrows, dtype=dtypes)
    df["timestamp"] = pd.to_datetime(df["timestamp"], format=C.TIMESTAMP_FORMAT,
                                     errors="coerce")
    for column in ID_FIELDS:
        if isinstance(df[column].dtype, pd.CategoricalDtype):
            df[column] = df[column].cat.reorder_categories(
                sorted(df[column].cat.categories))
    df = df.sort_values(CANONICAL_ORDER, kind="stable").reset_index(drop=True)

    if assign_node_ids:
        df["src"], df["dst"] = _node_ids(df)
    return df


def rows_needed_for(end_time, path=None) -> int:
    """
    How many leading file rows must be read to capture EVERY transaction with
    timestamp <= end_time.
    """
    ts = pd.read_csv(path or C.TRANS_PATH, usecols=[0], names=["t"], header=0)["t"]
    ts = pd.to_datetime(ts, format=C.TIMESTAMP_FORMAT, errors="coerce")
    in_window = (ts <= pd.Timestamp(end_time)).to_numpy().nonzero()[0]
    if in_window.size == 0:
        raise ValueError(f"No transactions at or before {end_time}")
    return int(in_window.max()) + 1


def load_window(end_time, path=None) -> pd.DataFrame:
    """
    Load a genuinely COMPLETE, contiguous time window [file start, end_time].
    """
    need = rows_needed_for(end_time, path=path)
    df = load_transactions(path=path, nrows=need, assign_node_ids=False)
    n_read = len(df)
    df = df[df["timestamp"] <= pd.Timestamp(end_time)].reset_index(drop=True)
    print(f"  [window] read {n_read:,} rows -> kept {len(df):,} in window "
          f"(dropped {n_read - len(df):,} out-of-window rows read along the way)")
    # Assign node ids only over the rows we keep, so the id space stays dense.
    df["src"], df["dst"] = _node_ids(df)
    return df


def _node_ids(df: pd.DataFrame):
    """Compact int node ids for (bank, account) pairs, shared across src and dst."""
    banks = pd.api.types.union_categoricals(
        [df["from_bank"], df["to_bank"]]).categories
    accts = pd.api.types.union_categoricals(
        [df["from_account"], df["to_account"]]).categories
    n_acc = len(accts)

    def key(bank_col, acct_col):
        b = df[bank_col].cat.set_categories(banks).cat.codes.to_numpy(np.int64)
        a = df[acct_col].cat.set_categories(accts).cat.codes.to_numpy(np.int64)
        return b * n_acc + a

    k_src, k_dst = key("from_bank", "from_account"), key("to_bank", "to_account")
    # Relabel the union of both endpoint sets into a dense 0..N-1 id space.
    _, inv = np.unique(np.concatenate([k_src, k_dst]), return_inverse=True)
    n = len(df)
    return inv[:n].astype(np.int32), inv[n:].astype(np.int32)


def _codes_equal(df: pd.DataFrame, col_a: str, col_b: str) -> np.ndarray:
    """Elementwise equality of two categorical columns, via a shared code space."""
    cats = pd.api.types.union_categoricals([df[col_a], df[col_b]]).categories
    a = df[col_a].cat.set_categories(cats).cat.codes.to_numpy()
    b = df[col_b].cat.set_categories(cats).cat.codes.to_numpy()
    return (a == b).astype(np.int8)


def time_span(df: pd.DataFrame) -> str:
    """Human-readable time coverage — always check this before trusting a sample."""
    lo, hi = df["timestamp"].min(), df["timestamp"].max()
    return f"{lo} -> {hi}  ({(hi - lo).total_seconds() / 86400:.2f} days)"


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add per-transaction features. Requires df sorted by timestamp.

    MUTATES `df` in place and returns it. Deliberate: this runs once over the full
    frame (tens of millions of rows) and copying would double peak RAM. Pass a copy
    yourself if you need the original preserved.

    Transaction intrinsics
      log_paid/log_recv : heavy-tailed amounts, log-compressed (see module docstring).
      amt_ratio         : paid != received means FX/fees/structuring (layering).
      same_currency     : hopping currencies obscures the trail (layering).
      cross_bank        : hopping banks breaks the audit trail.
      self_loop         : "Reinvestment" self-transfers are structurally different.
      hour/dow          : laundering scripts run at odd hours (empirically a top feature).

    Point-in-time structural (money-flow) — the strongest signals empirically
      src_outdeg   : prior sends    -> high = fan-out / SCATTER
      dst_indeg    : prior receives -> high = fan-in / GATHER (mule collection)
      src_amt_cum  : prior money sent     (volume, not just count)
      dst_amt_cum  : prior money received (a mule filling up fast)
    """
    df["log_paid"] = np.log1p(df["amount_paid"])
    df["log_recv"] = np.log1p(df["amount_received"])
    df["amt_ratio"] = df["amount_paid"] / (df["amount_received"] + 1e-6)

    # Compare via codes over a shared category set — `.astype(str)` here would
    # materialise tens of millions of Python strings.
    df["same_currency"] = _codes_equal(df, "recv_currency", "pay_currency")
    df["cross_bank"] = 1 - _codes_equal(df, "from_bank", "to_bank")
    df["self_loop"] = (df["src"].to_numpy() == df["dst"].to_numpy()).astype(np.int8)
    df["hour"] = df["timestamp"].dt.hour
    df["dow"] = df["timestamp"].dt.dayofweek

    # Prior-only cumulative structure (see module docstring on leakage).
    df["src_outdeg"] = df.groupby("src").cumcount()
    df["dst_indeg"] = df.groupby("dst").cumcount()
    # Cumulative money is as heavy-tailed as the amounts themselves -> log too.
    df["src_amt_cum"] = np.log1p(
        df.groupby("src")["amount_paid"].cumsum() - df["amount_paid"])
    df["dst_amt_cum"] = np.log1p(
        df.groupby("dst")["amount_received"].cumsum() - df["amount_received"])
    return df


def fit_categorical_encoders(train: pd.DataFrame) -> dict[str, dict]:
    """Learn category -> code maps from TRAIN only."""
    return {
        col: {v: i for i, v in enumerate(sorted(train[col].dropna().unique()))}
        for col in CATEGORICAL_SOURCES
    }


def apply_categorical_encoders(df: pd.DataFrame, encoders: dict[str, dict]) -> pd.DataFrame:
    """
    Map categories with the train-fitted encoders; unseen category (and NaN) -> -1.

    Done as a vectorised lookup over the (small) category set rather than
    `Series.map`: mapping a `category` column returns another Categorical, so
    filling the unseen value with -1 raises, and `astype(object)` first would
    materialise tens of millions of Python objects.

    Copies because callers pass `.iloc[...]` slices (views): writing to a view
    raises SettingWithCopyWarning and may mutate the parent frame.
    """
    df = df.copy()
    for col, mapping in encoders.items():
        cat = df[col]
        codes = cat.cat.codes.to_numpy()  # -1 where NaN
        lookup = np.array([mapping.get(c, -1) for c in cat.cat.categories],
                          dtype=np.int16)
        df[col + "_c"] = np.where(codes >= 0, lookup[np.maximum(codes, 0)], -1
                                  ).astype(np.int16)
    return df


def fit_scaler(train: pd.DataFrame, columns=None) -> StandardScaler:
    """
    Fit a StandardScaler on TRAIN only. Used for the linear / GNN path; trees do
    not need it (monotonic transforms don't change tree splits).
    """
    columns = columns or C.SCALED_FEATURES
    return StandardScaler().fit(train[columns].values)


def temporal_split(df: pd.DataFrame,
                   train_fraction: float = C.TRAIN_FRACTION,
                   val_fraction: float = C.VAL_FRACTION):
    """
    Chronological train -> val -> test. Never random: production trains on the past
    and scores the future.
    """
    n = len(df)
    i_train = int(n * train_fraction)
    i_val = int(n * (train_fraction + val_fraction))
    train, val, test = df.iloc[:i_train], df.iloc[i_train:i_val], df.iloc[i_val:]

    n_pos = int(train[C.TARGET].sum())
    if n_pos < C.MIN_TRAIN_POSITIVES:
        warnings.warn(
            f"Only {n_pos} laundering rows in train (<{C.MIN_TRAIN_POSITIVES}). "
            f"Laundering is temporally sparse early in the file — increase `nrows`, "
            f"or metrics will be unreliable (a 1.5M-row slice collapsed LightGBM "
            f"from 0.81 to 0.54 ROC-AUC this way).",
            stacklevel=2,
        )
    return train, val, test


def build_dataset(end_time=None, nrows: int | None = None, path=None,
                  with_velocity: bool = True, source: str = "csv",
                  negative_rate: float | None = None):
    """
    load -> engineer -> temporal 3-way split -> train-fitted encoders + scaler.

    `source="gold"` reads `gold.transaction_features`: features already computed by
    pipelines/spark/gold_features.py — the same rows the GX gate validated, the same
    definition serving reads. `source="csv"` recomputes them here, in pandas; that path
    exists for the notebook, which has no catalog to talk to.

    Pass `end_time` (preferred) to get a complete contiguous window; `nrows` is
    kept only for quick smoke tests and does NOT guarantee window completeness.

    Returns (train, val, test, artifacts) where artifacts carries the fitted
    encoders/scaler so inference reuses exactly the training-time transforms.
    """
    if source == "gold":
        from ml.aml.gold_source import load_gold

        df = load_gold(end_time=end_time, limit=nrows, negative_rate=negative_rate)
    elif source == "csv":
        if end_time is not None:
            df = load_window(end_time, path=path)
        else:
            df = load_transactions(path=path, nrows=nrows)
        df = engineer_features(df)

        # The twelve windowed features Flink serves from Redis, reconstructed on the
        # same 5-minute grid so training and serving read the same numbers.
        if with_velocity:
            df = add_velocity_features(df)
    else:
        raise ValueError(f"unknown source {source!r}: expected 'csv' or 'gold'")

    train, val, test = temporal_split(df)

    encoders = fit_categorical_encoders(train)
    train = apply_categorical_encoders(train, encoders)
    val = apply_categorical_encoders(val, encoders)
    test = apply_categorical_encoders(test, encoders)

    scaler = fit_scaler(train)
    return train, val, test, {"encoders": encoders, "scaler": scaler,
                              "negative_rate": float(df.attrs.get("negative_rate", 1.0))}


def load_accounts(path=None) -> pd.DataFrame:
    """Account -> Entity mapping. One Entity may own many accounts (mule networks)."""
    accounts = pd.read_csv(path or C.ACCOUNTS_PATH)
    accounts.columns = [c.strip().lower().replace(" ", "_") for c in accounts.columns]
    return accounts
