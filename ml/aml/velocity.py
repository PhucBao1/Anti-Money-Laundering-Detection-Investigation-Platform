"""
Point-in-time windowed features, reproducing what Flink's HOP windows emit.

Flink computes `sender_velocity_1h` as HOP(slide 5 minutes, size 1 hour) and pushes
the latest closed window into Redis. At scoring time the model therefore reads the
aggregate over `[b - 1h, b)` where `b` is the most recent 5-minute grid point at or
before the transaction. Not "the last hour" — the last hour *aligned to the grid*, and
never including the transaction being scored.

Reproducing that exactly is the whole point. A trailing-hour window computed off the
grid would differ from what serving reads by up to five minutes of traffic, which for
a mule mid-burst is the difference between `distinct_receivers_1h = 4` and `= 11`.
That is train/serve skew, and it is invisible: both sides look correct alone.

    transaction at 00:47:12
    b = 00:45:00                        <- most recent 5-minute grid point
    window = [23:45:00, 00:45:00)       <- what Flink last emitted, what Redis holds
    the transaction itself is excluded, and so are the 2m12s before it



Feature names match the Redis hash fields exactly (see
services/feature_materializer/src/feature_materializer/redis_sink.py). The model consumes the same keys
whether they were computed here or read from the online store.
"""
from __future__ import annotations

from collections import deque

import numpy as np
import pandas as pd

# Must agree with services/streaming_engine/src/streaming_engine/sql/views/*_1h.sql.
SLIDE_SECONDS = 5 * 60
WINDOW_SECONDS = 60 * 60
BUCKETS_PER_WINDOW = WINDOW_SECONDS // SLIDE_SECONDS   # 12

SENDER_FEATURES = [
    "tx_count_1h", "total_amount_1h", "avg_amount_1h", "max_amount_1h",
    "distinct_receivers_1h", "distinct_banks_1h", "cross_bank_ratio_1h",
]
RECEIVER_FEATURES = [
    "tx_count_in_1h", "total_amount_in_1h", "avg_amount_in_1h",
    "distinct_senders_1h", "distinct_sender_banks_1h",
]
VELOCITY_FEATURES = SENDER_FEATURES + RECEIVER_FEATURES


def _bucket_ordinal(timestamps: pd.Series) -> np.ndarray:
    """The 5-minute grid point at or before each timestamp, as an integer index."""
    seconds = timestamps.astype("int64").to_numpy() // 1_000_000_000
    return seconds // SLIDE_SECONDS


def _cross_bank(df: pd.DataFrame) -> np.ndarray:
    """Whether each transfer leaves its bank, robust to the two columns' dtypes."""
    left, right = df["from_bank"], df["to_bank"]
    if hasattr(left, "cat") and hasattr(right, "cat"):
        categories = pd.api.types.union_categoricals([left, right]).categories
        left = left.cat.set_categories(categories).cat.codes
        right = right.cat.set_categories(categories).cat.codes
    return (left.to_numpy() != right.to_numpy())


def _decrement(counts: dict, values: np.ndarray) -> None:
    """Remove one occurrence of each value; drop the key when it reaches zero."""
    for value in values:
        remaining = counts[value] - 1
        if remaining:
            counts[value] = remaining
        else:
            del counts[value]


def _rolling(account: np.ndarray, bucket: np.ndarray, party: np.ndarray,
             bank: np.ndarray, amount: np.ndarray, flag: np.ndarray):
    """
    For every (account, bucket) group, aggregate the twelve buckets strictly before it.

    Inputs must be sorted by (account, bucket). Returns per-group arrays; the caller
    maps them back onto rows.

    "Strictly before" is why a transaction can never see itself, and why two
    transactions in the same 5-minute bucket see the same window — exactly as they
    would at serving time, where Flink has not yet emitted a window ending after `b`.
    """
    n_rows = len(account)
    if n_rows == 0:
        empty = np.zeros(0)
        return (np.zeros(0, dtype=account.dtype), np.zeros(0, dtype=bucket.dtype),
                empty, empty, empty, empty, empty, empty, empty)

    # Group boundaries: a new group starts wherever (account, bucket) changes.
    changed = np.empty(n_rows, dtype=bool)
    changed[0] = True
    np.logical_or(account[1:] != account[:-1], bucket[1:] != bucket[:-1], out=changed[1:])
    starts = np.flatnonzero(changed)
    ends = np.append(starts[1:], n_rows)
    n_groups = len(starts)

    # Per-group aggregates, computed vectorised — the Python loop below only slides.
    group_n = (ends - starts).astype(np.float64)
    group_sum = np.add.reduceat(amount, starts)
    group_max = np.maximum.reduceat(amount, starts)
    group_flag = np.add.reduceat(flag, starts).astype(np.float64)
    group_account = account[starts]
    group_bucket = bucket[starts]

    out_n = np.zeros(n_groups)
    out_sum = np.zeros(n_groups)
    out_avg = np.zeros(n_groups)
    out_max = np.zeros(n_groups)
    out_parties = np.zeros(n_groups)
    out_banks = np.zeros(n_groups)
    out_ratio = np.zeros(n_groups)

    window: deque = deque()          # group indices, oldest first
    party_counts: dict = {}
    bank_counts: dict = {}
    maxima: deque = deque()
    running_n = running_sum = running_flag = 0.0
    current_account = group_account[0]

    for g in range(n_groups):
        if group_account[g] != current_account:
            # A new account: nothing it does may see the previous account's traffic.
            window.clear()
            maxima.clear()
            party_counts = {}
            bank_counts = {}
            running_n = running_sum = running_flag = 0.0
            current_account = group_account[g]

        b = group_bucket[g]
        while window and group_bucket[window[0]] <= b - BUCKETS_PER_WINDOW - 1:
            old = window.popleft()
            running_n -= group_n[old]
            running_sum -= group_sum[old]
            running_flag -= group_flag[old]
            maxima.popleft()
            _decrement(party_counts, party[starts[old]:ends[old]])
            _decrement(bank_counts, bank[starts[old]:ends[old]])

        out_n[g] = running_n
        out_sum[g] = running_sum
        out_avg[g] = running_sum / running_n if running_n else 0.0
        out_max[g] = max(maxima) if maxima else 0.0
        out_parties[g] = len(party_counts)
        out_banks[g] = len(bank_counts)
        out_ratio[g] = running_flag / running_n if running_n else 0.0

        # Only now does this bucket enter the window: group `g` never sees itself.
        start, end = starts[g], ends[g]
        window.append(g)
        running_n += group_n[g]
        running_sum += group_sum[g]
        running_flag += group_flag[g]
        maxima.append(group_max[g])
        for value in party[start:end]:
            party_counts[value] = party_counts.get(value, 0) + 1
        for value in bank[start:end]:
            bank_counts[value] = bank_counts.get(value, 0) + 1

    return (group_account, group_bucket, out_n, out_sum, out_avg, out_max,
            out_parties, out_banks, out_ratio)


def _windowed(df: pd.DataFrame, key: str, party: str, bank: str, amount: str,
              flag: str | None, names: list[str]) -> pd.DataFrame:
    order = np.lexsort((df["bucket"].to_numpy(), df[key].to_numpy()))
    flag_values = (df[flag].to_numpy()[order].astype(np.float64) if flag
                   else np.zeros(len(df)))

    account, bucket, n, total, avg, maximum, parties, banks, ratio = _rolling(
        df[key].to_numpy()[order],
        df["bucket"].to_numpy()[order],
        df[party].to_numpy()[order],
        df[bank].to_numpy()[order],
        df[amount].to_numpy()[order].astype(np.float64),
        flag_values,
    )

    columns = dict(zip(names, (n, total, avg, maximum, parties, banks, ratio)))
    return pd.DataFrame({key: account, "bucket": bucket, **columns})


def add_velocity_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add the twelve windowed features, matching the Flink views.

    `df` must be sorted by the canonical order (ml.aml.data.CANONICAL_ORDER) and carry
    the integer node ids `src`/`dst` plus `from_bank`/`to_bank`.
    """
    df["bucket"] = _bucket_ordinal(df["timestamp"])

    def codes(column):
        series = df[column]
        return series.cat.codes.to_numpy() if hasattr(series, "cat") else series.to_numpy()

    df["_from_bank_c"], df["_to_bank_c"] = codes("from_bank"), codes("to_bank")
    df["_cross_bank"] = _cross_bank(df).astype(np.int8)

    sender = _windowed(
        df, "src", "dst", "_to_bank_c", "amount_paid", "_cross_bank",
        ["tx_count_1h", "total_amount_1h", "avg_amount_1h", "max_amount_1h",
         "distinct_receivers_1h", "distinct_banks_1h", "cross_bank_ratio_1h"])

    receiver = _windowed(
        df, "dst", "src", "_from_bank_c", "amount_received", None,
        ["tx_count_in_1h", "total_amount_in_1h", "avg_amount_in_1h", "_max_in",
         "distinct_senders_1h", "distinct_sender_banks_1h", "_ratio_in"])
    receiver = receiver.drop(columns=["_max_in", "_ratio_in"])

    merged = (df.merge(sender, on=["src", "bucket"], how="left")
                .merge(receiver, on=["dst", "bucket"], how="left"))

    # An account's first-ever bucket has no prior window. Zeros, not NaN: an account
    # with no recent activity genuinely has none, and that is what the training frame
    # records for a first transaction.
    for column in VELOCITY_FEATURES:
        merged[column] = merged[column].fillna(0.0)

    merged.drop(columns=["bucket", "_from_bank_c", "_to_bank_c", "_cross_bank"],
                inplace=True)
    return merged