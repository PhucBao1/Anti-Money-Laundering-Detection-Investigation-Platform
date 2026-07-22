"""
Reading the money-flow graph out of the lakehouse, for an investigator.

WHY THIS IS SEPARATE FROM THE FEATURE PATH
------------------------------------------
Scoring reads a handful of pre-aggregated numbers from Redis in ~4 ms. Investigation is
the opposite: it reads whole rows, follows edges, and can afford a second, because a human
(or an agent) is about to spend ten minutes on the answer.

So this queries `gold.transaction_features` in the lakehouse directly. It is slower and it
is correct: an investigator asking "who has this account paid" must see the transfers, not
a summary of them.

THE HOP LIMIT IS NOT ARBITRARY
------------------------------
The graph is edge-heavy — 2.09M accounts, 31.9M transfers — and the degree distribution is
brutal: one account reached 5,229 distinct counterparties in a single hour. A 3-hop
neighbourhood of a hub is most of the dataset, and would take an investigation endpoint
down. Two hops is what a mule needs: one to see who feeds it, one to see who it feeds.
"""
from __future__ import annotations

import os
from functools import lru_cache

import numpy as np
import pandas as pd

# `account_edges`, not `transaction_features`. THE TABLE IS THE FIX.
#
# transaction_features is partitioned by days(event_time), and this module asked it:
#
#     WHERE src_node IN (...) OR dst_node IN (...)
#
# Iceberg pruned nothing. Not for want of a node partition — because of the OR. A file can be
# skipped only when EVERY branch of the predicate rules it out, and an OR across two DIFFERENT
# columns never can: a file whose src_node range excludes the account may still hold a row whose
# dst_node matches. So every hop read all 28 daily partitions, all 31.9M rows, 2.3 GB from
# object storage. A 2-hop neighbourhood scanned the whole table twice.
#
# Partitioning gold by node would not have helped either — an edge has two endpoints and you can
# only sort by one of them.
#
# gold.account_edges writes each transfer TWICE, once from each endpoint's point of view, so the
# two-column OR collapses into a one-column IN, which prunes. Bucketed 256 ways by node, an
# account's rows live in one bucket. See pipelines/spark/account_edges.py.
TABLE = ("gold", "account_edges")

# What an investigator needs to see about a transfer. Not the 27 features — those explain the
# SCORE, and they are already on the case. These explain the MONEY.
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
    # The node id is "bank_account" — alphanumerics and an underscore. Anything else is not
    # a node, and must not reach the row filter.
    if not node.replace("_", "").isalnum():
        raise ValueError(f"not a node id: {node!r}")
    return f"'{node}'"


def _transfers(nodes: set[str], limit: int) -> pd.DataFrame:
    """
    Every transfer with one endpoint in `nodes`, newest first.

    ONE COLUMN, and that is the whole point of the table underneath. `node IN (...)` prunes to
    the buckets those accounts hash into; the `src_node IN (...) OR dst_node IN (...)` this
    replaced could not prune at all, and read the entire lakehouse on every hop.
    """
    if not nodes:
        return pd.DataFrame(columns=["transaction_id", "event_time", "src_node", "dst_node",
                                     "payment_format", "pay_currency", "is_laundering",
                                     "amount"])

    ids = ", ".join(_quote(n) for n in nodes)
    # x2: each transfer appears once per endpoint, so a transfer BETWEEN two accounts in `nodes`
    # comes back twice. Ask for enough rows that the de-duplication below cannot starve the
    # caller of the limit it asked for.
    scan = _table().scan(
        row_filter=f"node IN ({ids})",
        selected_fields=COLUMNS,
        limit=limit * 2)
    frame = scan.to_pandas()
    if frame.empty:
        return frame

    # Back to (src, dst), because that is what a transfer IS and what every caller here reasons
    # about. The adjacency table's (node, counterparty, direction) shape exists for the QUERY
    # PLANNER, not for the investigator, and it should not leak past this function.
    outgoing = frame["direction"] == "out"
    frame["src_node"] = np.where(outgoing, frame["node"], frame["counterparty"])
    frame["dst_node"] = np.where(outgoing, frame["counterparty"], frame["node"])

    # Gold stores `log_paid`; an investigator wants dollars. log1p and expm1 are exact inverses,
    # so this is a change of units, not an approximation.
    frame["amount"] = np.expm1(frame["log_paid"].to_numpy(dtype=np.float64))

    return (frame.drop(columns=["log_paid", "node", "counterparty", "direction"])
                 .drop_duplicates(subset="transaction_id")
                 .sort_values("event_time", ascending=False)
                 .head(limit))


def account_history(node: str, limit: int = 100) -> dict:
    """This account's transfers, and a one-line shape of its behaviour."""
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
    """
    The money-flow graph around an account.

    Grown one hop at a time, because that is the only way to bound it: a hub with 5,229
    counterparties would otherwise return most of the lakehouse. Each hop is a scan, which
    is why `hops` is capped at 2.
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
        # A ring is a shape, and the shape is what an agent reasons about.
        "fan_out": len({e["dst_node"] for e in edges if e["src_node"] == node}),
        "fan_in": len({e["src_node"] for e in edges if e["dst_node"] == node}),
        "edges": edges,
    }
