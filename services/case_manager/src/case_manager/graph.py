"""Money-flow graph queries in Neo4j: rings, layering chains and paths between accounts.

Results are evidence for an analyst, not a classifier: most rings are ordinary trade.
Every query is bounded by hops, by path count or frontier size, and rings also by time.
See docs/engineering/DESIGN_NOTES.md#ring-queries.
"""
from __future__ import annotations

import os
from functools import lru_cache

# Hop ceiling for request-path queries: Cypher builds every path before filtering, and 12 hops
# times out. pipelines/graph/scan_rings.py covers longer rings as a batch job.
MAX_HOPS = 10
WINDOW_DAYS = 7
MAX_PATHS = 50


@lru_cache(maxsize=1)
def _driver():
    from neo4j import GraphDatabase

    return GraphDatabase.driver(
        os.getenv("NEO4J_URI", "bolt://fraud-neo4j:7687"),
        auth=("neo4j", os.environ["NEO4J_PASSWORD"]),
        max_connection_pool_size=20,
        connection_timeout=10,
    )


def _run(cypher: str, **params) -> list[dict]:
    with _driver().session() as session:
        return [record.data() for record in session.run(cypher, **params)]


# Each hop must be later than the one before. Without this clause the queries still return paths,
# but they match any two companies that trade in both directions.
_FORWARD_IN_TIME = """
  ALL(i IN range(0, size(relationships(path)) - 2)
      WHERE relationships(path)[i].at < relationships(path)[i + 1].at)
"""

# Accounts between the start and the end must be distinct. Otherwise self-transfers match as
# rings and rank first, because all of the money "comes back".
_DISTINCT_INTERMEDIARIES = """
  size(apoc.coll.toSet(nodes(path))) = size(nodes(path)) - 1
"""


# A 12-hop ring has an 11-hop return path.
RETURN_PATH_HOPS = 11

# Skip clearing accounts and other hubs. The 99th percentile out-degree is 147.
_HUB_DEGREE = 500

# Upper bound on paths kept per hop, so one hub cannot stall the consumer.
_FRONTIER_CAP = 20_000

_RING_SEED = """
MATCH (a:Account {accountId: $node})-[r:PAID]->(next:Account)
WHERE r.at < datetime($at)                                   // STRICTLY before. `<=` would let
                                                             // this transfer be evidence for itself.
  AND r.at >= datetime($at) - duration({days: $window})
  AND next.accountId <> $node
RETURN next.accountId AS current,
       toString(r.at) AS last_at,
       toString(r.at) AS opened,
       [$node, next.accountId] AS accounts,
       [r.amount]              AS amounts,
       1                       AS hops,
       duration.inDays(r.at, datetime($at)).days AS days
LIMIT $cap
"""

_RING_STEP = """
UNWIND $frontier AS f
MATCH (cur:Account {accountId: f.current})-[r:PAID]->(next:Account)
WHERE r.at > datetime(f.last_at)                             // forward in time, hop by hop
  AND r.at < datetime($at)                                   // and never past the transfer itself
  AND r.at >= datetime($at) - duration({days: $window})
  AND NOT next.accountId IN f.accounts                       // no revisits; a self-loop is not a ring
  AND next.out_deg <= $hub_degree
RETURN next.accountId          AS current,
       toString(r.at)          AS last_at,
       f.opened                AS opened,
       f.accounts + [next.accountId] AS accounts,
       f.amounts + [r.amount]        AS amounts,
       f.hops + 1                    AS hops,
       f.days                        AS days
LIMIT $cap
"""


def cycles_through(account: str, max_hops: int = 6, window_days: int = WINDOW_DAYS,
                   limit: int = MAX_PATHS) -> list[dict]:
    """Return rings that start and end at the account, ordered by the share of money returned."""
    cypher = f"""
    MATCH path = (a:Account {{accountId: $account}})-[:PAID*2..{min(max_hops, MAX_HOPS)}]->(a)
    WHERE {_FORWARD_IN_TIME}
      AND {_DISTINCT_INTERMEDIARIES}
      AND duration.inDays(relationships(path)[0].at,
                          relationships(path)[-1].at).days <= $window
    WITH path,
         [r IN relationships(path) | r.amount]  AS amounts,
         [n IN nodes(path) | n.accountId]       AS accounts,
         relationships(path)[0].at              AS opened,
         relationships(path)[-1].at             AS closed
    RETURN accounts,
           amounts,
           size(amounts)                        AS hops,
           amounts[0]                           AS amount_out,
           amounts[-1]                          AS amount_back,
           toString(opened)                     AS opened,
           toString(closed)                     AS closed,
           duration.inDays(opened, closed).days AS days,
           // How much of what left came back. A ring that returns 3% of the money is a
           // coincidence; one that returns 95% is a laundering cycle paying its fees.
           CASE WHEN amounts[0] > 0 THEN amounts[-1] / amounts[0] ELSE 0.0 END AS returned_ratio
    ORDER BY returned_ratio DESC, hops ASC
    LIMIT $limit
    """
    return _run(cypher, account=account, window=window_days, limit=limit)


def layering_chains(account: str, min_hops: int = 3, max_hops: int = 6,
                    window_days: int = WINDOW_DAYS, limit: int = MAX_PATHS) -> list[dict]:
    """Return chains of transfers leaving the account, fastest first.

    Ranked by mean dwell time, because layering moves money on within hours.
    """
    cypher = f"""
    MATCH path = (a:Account {{accountId: $account}})
                 -[:PAID*{min_hops}..{min(max_hops, MAX_HOPS)}]->(last:Account)
    WHERE {_FORWARD_IN_TIME}
      AND last <> a
      AND size(apoc.coll.toSet(nodes(path))) = size(nodes(path))
      AND duration.inDays(relationships(path)[0].at,
                          relationships(path)[-1].at).days <= $window
    WITH path,
         [n IN nodes(path) | n.accountId] AS accounts,
         [r IN relationships(path) | r.amount] AS amounts,
         relationships(path) AS hops
    // The dwell time at each intermediate account: how long it sat on the money.
    WITH accounts, amounts, hops,
         [i IN range(0, size(hops) - 2) |
             duration.inSeconds(hops[i].at, hops[i + 1].at).hours] AS dwell_hours
    RETURN accounts, amounts, size(hops) AS hops, dwell_hours,
           reduce(s = 0.0, h IN dwell_hours | s + h) / size(dwell_hours) AS mean_dwell_hours
    ORDER BY mean_dwell_hours ASC
    LIMIT $limit
    """
    return _run(cypher, account=account, window=window_days, limit=limit)


def shortest_path_between(source: str, target: str, max_hops: int = MAX_HOPS) -> list[dict]:
    """Return the shortest path by hop count, if its hops are in time order.

    A longer path that is in time order is not searched for.
    """
    # Clamped here as well as in the API, because other callers import this module directly.
    cypher = f"""
    MATCH (a:Account {{accountId: $source}}), (b:Account {{accountId: $target}})
    MATCH path = shortestPath((a)-[:PAID*1..{min(max_hops, MAX_HOPS)}]->(b))
    WHERE {_FORWARD_IN_TIME}
    RETURN [n IN nodes(path) | n.accountId] AS accounts,
           [r IN relationships(path) | r.amount] AS amounts,
           [r IN relationships(path) | toString(r.at)] AS times,
           length(path) AS hops
    """
    return _run(cypher, source=source, target=target)


def closes_a_ring(sender: str, receiver: str, at: str,
                  max_hops: int = RETURN_PATH_HOPS,
                  window_days: int = WINDOW_DAYS) -> dict | None:
    """Return the ring this transfer closes, or None. Too slow for scoring.

    Looks for a path from receiver back to sender lying entirely before `at`, so it uses no future
    information. "Is in a ring" must never be a model feature: at the first hop no ring exists yet.
    Do not replace the hop-by-hop walk with `shortestPath`; see DESIGN_NOTES.md#ring-queries.
    """
    ceiling = min(max_hops, RETURN_PATH_HOPS)

    frontier = _run(_RING_SEED, node=receiver, at=at, window=window_days, cap=_FRONTIER_CAP)

    for hop in range(2, ceiling + 1):
        arrived = [f for f in frontier if f["current"] == sender]
        if arrived:
            return _as_ring(sender, receiver, at, arrived[0])
        if not frontier:
            return None

        frontier = _run(_RING_STEP, frontier=frontier, at=at, window=window_days,
                        cap=_FRONTIER_CAP, hub_degree=_HUB_DEGREE)

    arrived = [f for f in frontier if f["current"] == sender]
    return _as_ring(sender, receiver, at, arrived[0]) if arrived else None


def _as_ring(sender: str, receiver: str, at: str, path: dict) -> dict:
    """Combine the return path with the transfer that closed it."""
    return {
        # The query returns only the path from receiver to sender, so add the closing transfer.
        "accounts": [sender] + path["accounts"],
        "amounts": path["amounts"],
        "hops": path["hops"] + 1,
        "opened": path["opened"],
        "days": path["days"],
        "closing_hop": f"{sender} -> {receiver}",
    }


def ring_summary(account: str, max_hops: int = 6, window_days: int = WINDOW_DAYS) -> dict:
    """Return the rings and chains through an account, with a plain-English summary."""
    cycles = cycles_through(account, max_hops, window_days, limit=5)
    chains = layering_chains(account, max_hops=max_hops, window_days=window_days, limit=5)

    return {
        "account": account,
        "cycles": cycles,
        "layering_chains": chains,
        "narrative": _narrate(account, cycles, chains, window_days),
    }


def _narrate(account: str, cycles: list[dict], chains: list[dict],
             window_days: int = WINDOW_DAYS) -> str:
    """Describe the best ring and the fastest chain, using only values from the graph."""
    if not cycles and not chains:
        return f"{account} sits on no ring or layering chain within {window_days} days."

    lines = []
    if cycles:
        best = cycles[0]
        lines.append(
            f"${best['amount_out']:,.0f} left {account}, passed through "
            f"{best['hops'] - 1} intermediate account(s) across {best['days']} day(s), and "
            f"${best['amount_back']:,.0f} returned to it "
            f"({best['returned_ratio']:.0%} of what went out). "
            f"Path: {' -> '.join(best['accounts'])}.")
        if len(cycles) > 1:
            lines.append(f"{len(cycles) - 1} further ring(s) pass through this account.")

    if chains:
        fastest = chains[0]
        lines.append(
            f"Money also moved out through a {fastest['hops']}-hop chain, each account holding "
            f"it a mean of {fastest['mean_dwell_hours']:.1f} hours. "
            f"Path: {' -> '.join(fastest['accounts'])}.")

    return " ".join(lines)
