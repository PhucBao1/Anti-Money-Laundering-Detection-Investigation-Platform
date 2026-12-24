"""Read an account's transfers from the lakehouse for investigation.

Reads full rows and may take a second, unlike the scoring path, which reads Redis aggregates.
"""
from __future__ import annotations

import os
from functools import lru_cache

import numpy as np
import pandas as pd

# Use `account_edges`, not `transaction_features`: it stores each transfer once per endpoint, so a
# lookup filters on one column and Iceberg can prune files. An OR over src and dst cannot prune.
# See docs/engineering/DESIGN_NOTES.md#account-edges.
TABLE = ("gold", "account_edges")

# The transfer itself. Model features are already stored on the case.
COLUMNS = ("transaction_id", "event_time", "node", "counterparty", "direction",
           "log_paid", "payment_format", "pay_currency", "is_laundering")


@lru_cache(maxsize=1)
def _table():
    from pyiceberg.catalog.sql import SqlCatalog

    catalog = SqlCatalog("lakehouse", **{
        "uri": os.getenv("ICEBERG_PY_URI",
                         "postgresql+psycopg2://admin:password@localhost:5432/iceberg_metadata"),
        "warehouse": os.getenv("ICEBERG_WAREHOUSE", "s3a://warehouse/"),
        "s3.endpoint": os.getenv("S3_ENDPOINT_HOST", "http://localhost:9000"),
        "s3.access-key-id": os.getenv("AWS_ACCESS_KEY_ID", "admin"),
        "s3.secret-access-key": os.getenv("AWS_SECRET_ACCESS_KEY", "password"),
        "s3.region": os.getenv("AWS_REGION", "us-east-1"),
        "s3.connect-timeout": "60",
        "s3.request-timeout": "300",
    })
    return catalog.load_table(TABLE)


def _quote(node: str) -> str:
    # Rejects anything that is not "<bank>_<account>": the value goes into the row filter.
    if not node.replace("_", "").isalnum():
        raise ValueError(f"not a node id: {node!r}")
    return f"'{node}'"


def _transfers(nodes: set[str], limit: int) -> pd.DataFrame:
    """Return transfers with an endpoint in `nodes`, newest first, one row per transfer."""
    if not nodes:
        return pd.DataFrame(columns=["transaction_id", "event_time", "src_node", "dst_node",
                                     "payment_format", "pay_currency", "is_laundering",
                                     "amount"])

    ids = ", ".join(_quote(n) for n in nodes)
    # A transfer between two requested accounts comes back twice, so scan extra rows to still have
    # `limit` left after de-duplication.
    scan = _table().scan(
        row_filter=f"node IN ({ids})",
        selected_fields=COLUMNS,
        limit=limit * 2)
    frame = scan.to_pandas()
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


def account_history(node: str, limit: int = 100) -> dict:
    """Return the account's transfers with counts and totals in each direction."""
    frame = _transfers({node}, limit)
    if frame.empty:
        return {"account": node, "transfers": [], "sent": 0, "received": 0}

    sent = frame[frame["src_node"] == node]
    received = frame[frame["dst_node"] == node]
    return {
        "account": node,
        "sent": len(sent),
        "received": len(received),
        "distinct_receivers": int(sent["dst_node"].nunique()),
        "distinct_senders": int(received["src_node"].nunique()),
        "total_sent": float(sent["amount"].sum()),
        "total_received": float(received["amount"].sum()),
        "transfers": frame.head(limit).to_dict(orient="records"),
    }


def neighbourhood(node: str, hops: int = 1, limit: int = 200) -> dict:
    """Return the transfers within `hops` of an account.

    Each hop is a table scan and a hub can have thousands of counterparties, so the API caps
    `hops` at 2.
    """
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
        "fan_out": len({e["dst_node"] for e in edges if e["src_node"] == node}),
        "fan_in": len({e["src_node"] for e in edges if e["dst_node"] == node}),
        "edges": edges,
    }
