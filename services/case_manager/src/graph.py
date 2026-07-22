"""
The questions SQL cannot ask.

`gold.account_edges` answers "who has this account dealt with" in 0.13 seconds, and that is what
it was built for. What no amount of tuning will get it to answer is:

    MATCH path = (a)-[:PAID*3..12]->(a)   RETURN path

A VARIABLE-LENGTH path. In SQL that is a recursive CTE joining a 63.8M-row table to itself an
unknown number of times, and it does not finish. Here each hop follows a pointer, and the cost
is the size of the ANSWER, not the size of the table.

WHY THIS IS WORTH A DATABASE
----------------------------
Measured, against IBM's own typology answer key: at the deployed alert budget, LightGBM catches
56.4% of CYCLE transactions — its WORST of the eight typologies, exactly as the hop count
predicts. No feature of one row can see a ring. Neither can a 2-layer GNN, whose receptive field
stops two hops out. Both models detect that the ACCOUNTS are unusual; neither detects the SHAPE.

AND A CYCLE QUERY IS NOT A CLASSIFIER
-------------------------------------
Most cycles in a 2.07M-account graph are innocent. A pays B, B pays A back next month — that is
a ring, and it is commerce. So these queries are a CANDIDATE GENERATOR and an EVIDENCE SOURCE,
not a detector, and pretending otherwise would flood an analyst with true-but-meaningless rings.

Two things make them useful anyway:

  * TIME-RESPECTING. Money moves forward. A ring whose hops are not in increasing time order is
    not a ring, it is a coincidence of who-paid-whom, and there are millions of those.
  * A WINDOW. IBM's planted cycles close in days (the example in HI-Medium_Patterns.txt closes
    in about 42 hours). A ring that takes three weeks is a supply chain.

WHAT IT GIVES BACK THAT A SCORE CANNOT
--------------------------------------
The ring itself. "0.94" is not something a compliance officer can file. "$2.3M moved through
five accounts across four days and returned to its origin" is a SAR, and it is the reason the
investigation substrate exists at all.
"""
from __future__ import annotations

import os
from functools import lru_cache

# A hub reached 5,229 distinct counterparties in a single hour. A 12-hop walk through one of
# those does not come back, and an investigation endpoint that hangs is worse than one that says
# no. Every query below is bounded — by hops, by time, and by the number of paths returned.
# 10, not 12. Measured on the real graph: a naive Cypher `[:PAID*2..12]` takes 32s and times
# out, because it builds every path before filtering. 10 hops returns in 2.3s. Rings LONGER than
# that are found by pipelines/graph/find_rings.py, which prunes DURING expansion and does 12 hops
# in one second — but it is a batch job, and this is a request path.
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


# ==========================================================================================
# TIME-RESPECTING, always. `reduce` walks the path and asserts each hop is later than the last.
#
# Dropping that one clause is the difference between finding laundering rings and finding every
# pair of companies that trade in both directions. The query would still return paths, it would
# still look like it worked, and the answer would be worthless.
# ==========================================================================================
_FORWARD_IN_TIME = """
  ALL(i IN range(0, size(relationships(path)) - 2)
      WHERE relationships(path)[i].at < relationships(path)[i + 1].at)
"""

# ==========================================================================================
# AND THE ACCOUNTS IN BETWEEN MUST BE DIFFERENT ACCOUNTS.
#
# Without this, the first ring query run against the real graph came back with:
#
#     accounts: ["0134266_814167590", "0134266_814167590", "0134266_814167590"]
#
# A SELF-LOOP. The account paid itself, twice, and the pattern `(a)-[:PAID*2..8]->(a)` matched it
# happily — it is, technically, a path that leaves `a` and returns to `a`.
#
# `self_loop` is one of the 27 model features, so these are not rare: an internal transfer
# between two ledgers of the same account is an ordinary thing. Returned unfiltered, they would
# have been the TOP result of every ring query, ranked first by "how much came back" — because
# money you send yourself comes back in full.
#
# The Spark job that measured the 271x enrichment had this filter (`a != b && b != c`). The
# Cypher did not, and nothing would have told me: the query ran, returned paths, and every one of
# them was a lie that looked like the headline finding.
# ==========================================================================================
_DISTINCT_INTERMEDIARIES = """
  size(apoc.coll.toSet(nodes(path))) = size(nodes(path)) - 1
"""


# ==========================================================================================
# THE RING-CLOSING WALK.
#
# `closes_a_ring` asks: is there a time-respecting path from the RECEIVER back to the SENDER,
# lying entirely in the window before this transfer? Two obvious ways to write that are wrong:
#
#   * shortestPath + WHERE. Neo4j finds the shortest path by HOP COUNT and then applies the
#     predicate. If that path is not time-respecting it returns NOTHING — it does not go looking
#     for a longer path that is. On the real 12-hop ring, the closing transfer came back as
#     "no ring". And one hop took 26.7 seconds while the planner explored a hub.
#
#   * A plain `[:PAID*1..11]` with the predicates. Cypher builds every path first; at an average
#     out-degree of 15 that is 15^11 paths and it does not return.
#
# So: expand ONE HOP AT A TIME, and discard everything that cannot lead back before taking the
# next step. The time bound is brutal — every hop must be later than the last AND inside the
# window — so the frontier shrinks instead of exploding.
# ==========================================================================================

# A 12-hop RING has an 11-hop RETURN PATH. The first version of this capped at 10 and cut off, by
# exactly one hop, the ring it existed to find.
RETURN_PATH_HOPS = 11

# A clearing account with 1,076,979 outgoing transfers is not a ring participant, it is plumbing.
# The 99th percentile out-degree is 147.
_HUB_DEGREE = 500

# The frontier is bounded. A case that opens slowly is a case; a case-manager that hangs on one
# hub account stops opening cases at all.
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
    """
    Money that left this account and came back.

    The one shape neither model on this platform can see, and the one that writes itself into a
    narrative: "$2.3M left 66_MULE_OUT, passed through five accounts across four days, and
    returned."
    """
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
    """
    STACK: money walked through a chain of accounts, each one holding it briefly.

    The signature is not the amount — IBM's own STACK examples change currency at every hop — it
    is the SPEED. A legitimate payment chain has each account holding funds for days. A layering
    chain moves them within hours, because the point is distance from the source, not use of the
    money.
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
    """
    How is this account connected to that one?

    The question an investigator asks when two names show up in the same file, and the one that
    is genuinely impossible in SQL: the answer's length is not known before it is found.
    """
    # Clamped HERE, not in the route. The API caps `max_hops` at 8, but a caller that imports
    # this module directly is a caller the API cannot protect — and the thing being protected is
    # a database that a 40-hop walk through a 5,229-degree hub will not return from.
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
    """
    Does THIS transfer close a ring? The only ring question that is point-in-time valid.

    THE MISTAKE THIS EXISTS TO AVOID
    --------------------------------
    A time-respecting triangle is 271x enriched for laundering — measured, on the full graph. The
    obvious next move is `in_3cycle` as a model feature. It is LEAKAGE, and it is exactly the class
    of bug this platform already paid for once with `historical_fraud_rate`.

    A ring A->B->C->A has its first hop at t1 and closes at t3. **At t1 the ring does not exist.**
    Labelling the transfer A->B with `in_3cycle=true` uses information from t3 — the future. It
    would train beautifully and it would be UNCOMPUTABLE at serving time, because when A pays B
    nobody knows the money will come home five days later.

    THE QUESTION THAT IS VALID
    --------------------------
    For the CLOSING hop C->A at t3, every other edge of the ring is in the PAST. So:

        is there a path  receiver -> ... -> sender  lying entirely in the window before `at`?

    Everything it reads already happened. It leaks nothing, and it is the single transfer most
    worth stopping — the moment the money comes home.

    AND IT IS NOT A HOT-PATH FEATURE
    --------------------------------
    This query takes about a second; the scoring budget is four milliseconds. It runs on the
    ~12,000 transfers the model already flagged, asynchronously, when a case is opened — not on all
    31.9M. The payment has already been decided; an analyst is about to spend ten minutes on it.

    NOT shortestPath, AND NOT ONE CYPHER QUERY
    ------------------------------------------
    Both were tried against the real graph and both were wrong — in ways that returned an answer.

      * `shortestPath((b)-[:PAID*1..n]->(a)) WHERE <time constraints>` finds THE shortest path by
        HOP COUNT, and only then applies the predicate. If that path is not time-respecting it
        returns nothing; it does NOT go looking for a longer path that is. Asked about the real
        12-hop ring, the transfer that closes it came back "no ring". And one hop of that check
        took 26.7 SECONDS while the planner explored a hub.

      * A plain `[:PAID*1..11]` with the predicates builds every path first. At an average
        out-degree of 15 that is 15^11 paths, and it does not return.

    So: the same frontier expansion as pipelines/graph/find_rings.py. Walk forward one hop at a
    time and discard everything that cannot lead back to `sender` BEFORE taking the next step. The
    time bound is brutal, so the frontier shrinks instead of exploding.
    """
    # 11, not 10. A 12-hop RING has an 11-hop RETURN PATH, and the first version of this capped at
    # 10 — cutting off, by exactly one hop, the ring it was written to find.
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
    """The path back, plus the transfer that closed it."""
    return {
        # The graph was asked for the path from RECEIVER back to SENDER. This transfer — the one
        # being scored — is the hop that closes the ring, and it is not in that path. A narrative
        # built from the query alone would be missing the very transfer it is about.
        "accounts": [sender] + path["accounts"],
        "amounts": path["amounts"],
        "hops": path["hops"] + 1,
        "opened": path["opened"],
        "days": path["days"],
        "closing_hop": f"{sender} -> {receiver}",
    }


def ring_summary(account: str) -> dict:
    """
    One paragraph an analyst — or an agent — can act on.

    This is the whole reason the graph store is here. A model says "0.94", and there is nothing
    to file. This says what happened.
    """
    cycles = cycles_through(account, limit=5)
    chains = layering_chains(account, limit=5)

    return {
        "account": account,
        "cycles": cycles,
        "layering_chains": chains,
        "narrative": _narrate(account, cycles, chains),
    }


def _narrate(account: str, cycles: list[dict], chains: list[dict]) -> str:
    """
    English, from the graph. Not from a language model — this is the EVIDENCE the language model
    would be given, and it has to be true before anything is asked to write about it.
    """
    if not cycles and not chains:
        return f"{account} sits on no ring or layering chain within the last {WINDOW_DAYS} days."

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
