from __future__ import annotations

import os

import numpy as np
import pandas as pd

from ml.aml import config as C
from ml.aml.data import CANONICAL_ORDER, CATEGORICAL_SOURCES

GOLD_TABLE = ("gold", "transaction_features")

# Gold speaks the platform's column names; the training frame speaks pandas'.
RENAMES = {"event_time": "timestamp", "payment_format": "pay_format"}

# Written by Spark for provenance, meaningless to the model.
DROPPED = ["processed_at", "event_date"]


def _catalog():
    """
    The same JDBC catalog Spark and Flink write. Defaults point at the published
    container ports, so a laptop trainer reaches it without joining the compose network.
    """
    from pyiceberg.catalog.sql import SqlCatalog

    return SqlCatalog("lakehouse", **{
        "uri": os.getenv("ICEBERG_PY_URI",
                         "postgresql+psycopg2://admin:password@localhost:5432/iceberg_metadata"),
        "warehouse": os.getenv("ICEBERG_WAREHOUSE", "s3a://warehouse/"),
        "s3.endpoint": os.getenv("S3_ENDPOINT_HOST", "http://localhost:9000"),
        "s3.access-key-id": os.getenv("AWS_ACCESS_KEY_ID", "admin"),
        "s3.secret-access-key": os.getenv("AWS_SECRET_ACCESS_KEY", "password"),
        "s3.region": os.getenv("AWS_REGION", "us-east-1"),
        "s3.connect-timeout": os.getenv("S3_CONNECT_TIMEOUT", "60"),
        "s3.request-timeout": os.getenv("S3_REQUEST_TIMEOUT", "600"),
    })


def _before(end_time) -> str:
    stamp = pd.Timestamp(end_time)
    stamp = stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")
    return f"event_time <= '{stamp.isoformat()}'"


def _account_sampled_frame(table, row_filter, account_rate: float, seed: int) -> pd.DataFrame:
    """
    Sample ACCOUNTS, then keep EVERY transaction of the accounts we kept — across all
    days, the account's complete timeline.

    WHY THE SAMPLING UNIT MATTERS
    -----------------------------
    Row-level sampling (`negative_rate`) is right for the GBM: each row already carries
    the account's whole history, frozen into `src_outdeg`, `src_amt_cum` and the velocity
    features by Spark. Drop a sibling row and the retained one still says "this account
    has sent 1,400 times before". The row is a self-contained summary.

    A GNN gets no summary. It gets the EDGES and learns by passing messages along them.
    Thin the edges and a mule that fanned out to 47 receivers looks like it fanned out to
    5 — the topology IS the signal, and row-level sampling erases it.

    So here the unit is the account. Keep an account and you keep all 28 days of it: its
    full timeline, and a local neighbourhood with no holes.

      * every account that TOUCHES laundering is kept, on either side of the transfer —
        a mule is not always the sender;
      * a fraction `account_rate` of the rest is kept, so the clean class is still a
        graph and not a cloud of disconnected edges;
      * an edge survives if EITHER endpoint was kept, which pulls a mule's counterparties
        in with it rather than clipping its fan-out at the boundary.

    Two passes over the table, both bounded in memory: the first reads only the three
    columns it needs to decide, the second reads the rows.
    """
    rng = np.random.default_rng(seed)

    def scan_for(fields=None):
        kwargs = {"selected_fields": fields} if fields else {}
        if row_filter:
            kwargs["row_filter"] = row_filter
        return table.scan(**kwargs).to_arrow_batch_reader()

    # Pass 1 — decide WHICH ACCOUNTS, reading only the columns that inform the decision.
    dirty: set = set()
    everyone: set = set()
    for batch in scan_for(("src_node", "dst_node", C.TARGET)):
        frame = batch.to_pandas()
        src, dst = frame["src_node"].to_numpy(), frame["dst_node"].to_numpy()
        everyone.update(src)
        everyone.update(dst)
        laundering = frame[C.TARGET].to_numpy().astype(bool)
        dirty.update(src[laundering])
        dirty.update(dst[laundering])

    clean = np.array(sorted(everyone - dirty))
    sampled = clean[rng.random(len(clean)) < account_rate] if account_rate < 1.0 else clean
    keep = np.array(sorted(dirty | set(sampled)))

    print(f"  [accounts] {len(everyone):,} total | {len(dirty):,} touch laundering (all kept) "
          f"| {len(sampled):,} of {len(clean):,} clean sampled at {account_rate:.0%} "
          f"| {len(keep):,} kept")

    # Pass 2 — keep every transaction of every kept account, all days.
    kept = []
    for batch in scan_for():
        frame = batch.to_pandas()
        touches = (np.isin(frame["src_node"].to_numpy(), keep)
                   | np.isin(frame["dst_node"].to_numpy(), keep))
        if touches.any():
            kept.append(frame.loc[touches])

    return pd.concat(kept, ignore_index=True) if kept else pd.DataFrame()


def _downsampled_frame(scan, negative_rate: float, seed: int) -> pd.DataFrame:
    """
    Stream the scan in Arrow batches, keeping EVERY laundering row and a `negative_rate`
    fraction of the rest.
    """
    rng = np.random.default_rng(seed)
    kept = []
    for batch in scan.to_arrow_batch_reader():
        frame = batch.to_pandas()
        is_positive = frame[C.TARGET].to_numpy().astype(bool)
        keep = is_positive | (rng.random(len(frame)) < negative_rate)
        if keep.any():
            kept.append(frame.loc[keep])

    if not kept:
        return pd.DataFrame()
    return pd.concat(kept, ignore_index=True)


def load_gold(end_time=None, limit: int | None = None,
              negative_rate: float | None = None, seed: int = 42) -> pd.DataFrame:
    """
    Load `gold.transaction_features` as a training frame.

    `end_time` prunes at the storage layer: gold is partitioned by day, so Iceberg
    skips the files entirely rather than reading and filtering them.

    `negative_rate` keeps every laundering row and that fraction of the others. The
    rate is recorded on the frame (`df.attrs["negative_rate"]`) because everything
    downstream — the calibrator, the threshold, the reported precision — has to know
    that the class balance it is looking at is not the one production sees.
    """
    table = _catalog().load_table(GOLD_TABLE)
    scan = table.scan(row_filter=_before(end_time)) if end_time else table.scan()
    if limit is not None:
        scan = scan.limit(limit)

    if negative_rate is not None and not 0 < negative_rate <= 1:
        raise ValueError(f"negative_rate must be in (0, 1], got {negative_rate}")

    if negative_rate is None or negative_rate == 1.0:
        df = scan.to_pandas()
    else:
        df = _downsampled_frame(scan, negative_rate, seed)

    df = df.rename(columns=RENAMES).drop(columns=DROPPED, errors="ignore")
    if df.empty:
        raise ValueError(f"gold.transaction_features has no rows at or before {end_time}")

    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_localize(None)
    df[C.TARGET] = df[C.TARGET].astype(np.int8)
    for column in CATEGORICAL_SOURCES:
        df[column] = df[column].astype("category")
    # Bank/account keys are the tie-break in CANONICAL_ORDER, and the CSV path reads
    # them as categoricals with lexicographic categories. Match, or the two paths sort
    # ties differently and their point-in-time windows disagree.
    for column in ("from_bank", "from_account", "to_bank", "to_account"):
        df[column] = df[column].astype("category").cat.reorder_categories(
            sorted(df[column].unique()))

    df = df.sort_values(CANONICAL_ORDER, kind="stable").reset_index(drop=True)
    df["src"], df["dst"] = _node_ids(df)
    # Travels with the frame: a consumer that forgets the rate reports a precision that
    # is inflated by roughly 1/rate and never notices.
    df.attrs["negative_rate"] = 1.0 if negative_rate is None else float(negative_rate)
    return df


def _node_ids(df: pd.DataFrame):
    """
    Dense integer ids over the union of both endpoints — the GNN's node space.

    Spark already emitted `src_node`/`dst_node` as "bank_account" strings, so unlike
    the CSV path there is nothing to reconstruct: factorize the union and split it.
    """
    both = pd.concat([df["src_node"], df["dst_node"]], ignore_index=True)
    codes, _ = pd.factorize(both, sort=True)
    n = len(df)
    return codes[:n].astype(np.int32), codes[n:].astype(np.int32)