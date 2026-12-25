"""Read an account's transfers for investigation.

TRANSFERS_SOURCE says where from: `iceberg` for the lakehouse, `parquet` for the local store
pipelines/jobs/build_transfers.py writes, which needs no other service.
Reads full rows and may take a second, unlike the scoring path, which reads Redis aggregates.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from case_manager.parties import canonical
from fincrime_core.lakehouse.catalog import open_catalog

# Use `account_edges`, not `transaction_features`: it stores each transfer once per endpoint, so a
# lookup filters on one column and Iceberg can prune files. An OR over src and dst cannot prune.
# See docs/engineering/DESIGN_NOTES.md#account-edges.
TABLE = ("gold", "account_edges")

# Never `is_laundering`: showing the dataset's answer would decide the investigation.
COLUMNS = ("transaction_id", "event_time", "node", "counterparty", "direction",
           "log_paid", "payment_format", "pay_currency")


SOURCE = os.getenv("TRANSFERS_SOURCE", "iceberg")
TRANSFERS_PATH = os.getenv("TRANSFERS_PATH", "data/transfers/transfers.parquet")


class Unavailable(RuntimeError):
    """The transfer store cannot be read. A case can still be worked from its evidence."""


@lru_cache(maxsize=1)
def _table():
    return open_catalog().load_table(TABLE)


def _quote(node: str) -> str:
    # Rejects anything that is not "<bank>_<account>": the value goes into the row filter.
    if not node.replace("_", "").isalnum():
        raise ValueError(f"not a node id: {node!r}")
    return f"'{node}'"


def _transfers(nodes: set[str], limit: int) -> pd.DataFrame:
    """Return transfers with an endpoint in `nodes`, newest first, one row per transfer."""
    if not nodes:
        return pd.DataFrame(columns=["transaction_id", "event_time", "src_node", "dst_node",
                                     "payment_format", "pay_currency", "amount"])

    if SOURCE == "parquet":
        return _from_parquet(nodes, limit)

    ids = ", ".join(_quote(n) for n in nodes)
    # A transfer between two requested accounts comes back twice, so scan extra rows to still have
    # `limit` left after de-duplication.
    try:
        frame = _table().scan(
            row_filter=f"node IN ({ids})",
            selected_fields=COLUMNS,
            limit=limit * 2).to_pandas()
    except Exception as exc:
        # The catalog and the object store each fail in their own way.
        raise Unavailable(f"lakehouse: {type(exc).__name__}") from exc
    if frame.empty:
        return frame

    # Convert back to (src, dst); the per-endpoint layout stays inside this function.
    outgoing = frame["direction"] == "out"
    frame["src_node"] = np.where(outgoing, frame["node"], frame["counterparty"])
    frame["dst_node"] = np.where(outgoing, frame["counterparty"], frame["node"])

    # Gold stores log1p(amount); expm1 is its exact inverse.
    frame["amount"] = np.expm1(frame["log_paid"].to_numpy(dtype=np.float64))

    return (frame.drop(columns=["log_paid", "node", "counterparty", "direction"])
                 .drop_duplicates(subset="transaction_id")
                 .sort_values("event_time", ascending=False)
                 .head(limit))


def _from_parquet(nodes: set[str], limit: int) -> pd.DataFrame:
    import duckdb

    if not Path(TRANSFERS_PATH).exists():
        raise Unavailable(f"no transfer store at {TRANSFERS_PATH}; run `make transfers`")
    accounts = sorted({canonical(node) for node in nodes})
    con = duckdb.connect()
    try:
        con.execute("SET threads = 2")
        frame = con.execute(
            "SELECT DISTINCT transaction_id, event_time, src_node, dst_node, payment_format,"
            "       pay_currency, exp(CAST(log_paid AS DOUBLE)) - 1 AS amount"
            "  FROM read_parquet(?) WHERE account_key IN (SELECT unnest(?))"
            " ORDER BY event_time DESC, transaction_id LIMIT ?",
            [TRANSFERS_PATH, accounts, limit]).df()
    except duckdb.Error as exc:
        raise Unavailable(str(exc)) from exc
    finally:
        con.close()
    # Stored without a zone; the dataset's times are UTC.
    frame["event_time"] = frame["event_time"].dt.tz_localize("UTC")
    frame["amount"] = frame["amount"].round(2)
    return frame


def account_history(node: str, limit: int = 100) -> dict:
    """Return the account's transfers with counts and totals in each direction."""
    frame = _transfers({node}, limit)
    if frame.empty:
        return {"account": node, "transfers": [], "sent": 0, "received": 0}

    def totals(side: pd.DataFrame) -> dict[str, float]:
        return {str(currency): round(float(amount), 2) for currency, amount in
                side.groupby("pay_currency", observed=True)["amount"].sum().items()}

    # The customer file writes an account without the leading zeros a transfer has.
    key = canonical(node)
    sent = frame[frame["src_node"].map(canonical) == key]
    received = frame[frame["dst_node"].map(canonical) == key]
    return {
        "account": node,
        "sent": len(sent),
        "received": len(received),
        "distinct_receivers": int(sent["dst_node"].nunique()),
        "distinct_senders": int(received["src_node"].nunique()),
        "sent_totals": totals(sent),
        "received_totals": totals(received),
        "transfers": frame.head(limit).to_dict(orient="records"),
    }


def neighbourhood(node: str, hops: int = 1, limit: int = 200) -> dict:
    """Return the transfers within `hops` of an account.

    Each hop is a table scan and a hub can have thousands of counterparties, so the API caps
    `hops` at 2.
    """
    key = canonical(node)
    frontier = {node}
    seen: set[str] = set()
    edges: list[dict] = []

    for _ in range(hops):
        frame = _transfers(frontier - seen, limit)
        seen |= frontier
        if frame.empty:
            break
        edges.extend(frame.to_dict(orient="records"))
        frontier = (set(frame["src_node"]) | set(frame["dst_node"])) - seen

    accounts = {e["src_node"] for e in edges} | {e["dst_node"] for e in edges}
    return {
        "centre": node,
        "hops": hops,
        "accounts": len(accounts),
        "transfers": len(edges),
        "fan_out": len({e["dst_node"] for e in edges if canonical(e["src_node"]) == key}),
        "fan_in": len({e["src_node"] for e in edges if canonical(e["dst_node"]) == key}),
        "edges": edges,
    }
