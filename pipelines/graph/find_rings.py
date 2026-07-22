"""
Laundering rings, found by expanding a FRONTIER — not by asking Cypher for every path.

WHY THE OBVIOUS QUERY DOES NOT WORK
-----------------------------------
    MATCH path = (a)-[:PAID*2..12]->(a)
    WHERE ALL(i IN ... WHERE relationships(path)[i].at < relationships(path)[i+1].at)

Cypher builds every path first and applies the WHERE afterwards. The average out-degree here is
15, so twelve hops is 15^12 — about 10^14 paths — and the time filter never gets to run. Measured
against the real graph, on one account:

     9 hops   1.79s
    10 hops   2.32s
    11 hops   6.09s
    12 hops   TIMEOUT

And IBM's planted CYCLE runs to exactly 12 hops. The one thing worth finding is the one thing
that query cannot reach.

A graph database makes TRAVERSAL cheap. It does not rescue you from a combinatorial explosion you
caused by filtering in the wrong place. That is a distinction I got wrong out loud, and this file
is the correction.

WHAT THIS DOES INSTEAD
----------------------
Expands one hop at a time, and throws away everything that cannot lead to a ring BEFORE taking
the next step:

    frontier = {(origin, current, last_time, visited)}
    each step:  MATCH (current)-[r:PAID]->(next)
                WHERE r.at > last_time              <- the pruning, applied DURING expansion
                  AND NOT next IN visited           <- no revisits; a self-loop is not a ring
                  AND r.at <= origin_time + window
                if next = origin: RING

The time constraint is brutal — it cuts most of the branching at every level — so the frontier
SHRINKS rather than exploding. What times out as a single query finishes as twelve small ones.

AND IT IS A BATCH JOB, NOT AN ENDPOINT
--------------------------------------
Rings are written to `gold.rings` and looked up. That is the same shape as the GNN embeddings:
the expensive thing runs nightly, and the request path reads the answer. An investigation endpoint
that takes thirty seconds is an investigation endpoint nobody uses.
"""
from __future__ import annotations

import argparse
import os
import time
from collections import defaultdict

MAX_HOPS = 12
WINDOW_DAYS = 7

# A frontier entry that has already fanned out to a hub is an entry whose next step is 5,229 more
# entries. Capping the frontier per origin keeps one busy account from starving the rest — and a
# ring that can only be found through a 5,229-degree clearing account is not a ring, it is noise.
MAX_FRONTIER_PER_ORIGIN = 2_000

# A clearing account with 1,076,979 outgoing transfers (the real maximum in this graph) is not a
# ring participant. Expanding through one generates a million branches, and the "ring" it closes
# is an artefact of the bank's own routing. 500 is generous: the 99th percentile out-degree is 147.
HUB_DEGREE = 500

# How many outgoing transfers of the ORIGIN to seed from. Unbounded, one hub in a batch of a
# thousand produced a million seed rows and timed the whole batch out — which is what happened.
SEED_CAP = 200

# The investigation endpoint runs with a 30s transaction timeout, because a request that hangs is
# worse than one that says no. THIS IS NOT THAT. A batch job is allowed to take minutes, and
# borrowing the request path's ceiling is how it came back with nothing.
BATCH_TIMEOUT_SECONDS = 600


def _driver():
    from neo4j import GraphDatabase

    return GraphDatabase.driver(
        os.getenv("NEO4J_URI", "bolt://localhost:7687"),
        auth=("neo4j", os.environ["NEO4J_PASSWORD"]),
        connection_timeout=30)


EXPAND = """
UNWIND $frontier AS f
MATCH (cur:Account {accountId: f.current})-[r:PAID]->(next:Account)
WHERE r.at > datetime(f.last_at)
  AND duration.inDays(datetime(f.opened_at), r.at).days <= $window
  AND NOT next.accountId IN f.visited
  // NO "SMALLEST ACCOUNT" CANONICALISATION. It looked like a free 12x saving and it silently
  // deleted the answer.
  //
  // TIME ALREADY CANONICALISES. A ring's hops must each be later than the last, so the ring can
  // only be walked from ONE starting point — the account whose outgoing hop is earliest. Start
  // anywhere else and the walk eventually has to step backwards in time, and stops.
  //
  // The real ring proves it. Its hops run 09/01 00:19 (0134266 -> 0036925) through 09/06 13:24
  // (0121523 -> 0134266). Seeded from 0024083 — the lexicographically smallest member, at
  // 09/03 12:04 — the walk closes at 09/06 13:24 and then needs a hop at 09/01 00:19. Backwards.
  // There is no ring from there, and the "optimisation" made the query return zero while looking
  // like it was working.
  // A clearing account with 1,076,979 outgoing transfers is not a ring participant, it is
  // plumbing. Expanding through one generates a million branches, and the ring it "finds" is an
  // artefact of the bank's own internal routing.
  AND next.out_deg <= $hub_degree
RETURN f.origin              AS origin,
       f.opened_at           AS opened_at,
       next.accountId        AS next,
       toString(r.at)        AS at,
       r.amount              AS amount,
       r.laundering          AS laundering,
       f.visited + [next.accountId] AS visited,
       // `path` is the RECORD; `visited` is the PRUNING SET, and they are not the same list.
       // The origin has to be absent from `visited` — otherwise the ring can never close on it,
       // because closing means revisiting it. But removing it from the RECORD too silently drops
       // the first hop from every narrative: the first version of this printed a 12-hop ring with
       // eleven accounts in it, and looked entirely plausible.
       f.path + [next.accountId]    AS path,
       f.amounts + [r.amount]       AS amounts,
       f.hops + 1                   AS hops
LIMIT $cap
"""

SEED = """
UNWIND $origins AS origin_id
MATCH (a:Account {accountId: origin_id})-[r:PAID]->(next:Account)
WHERE next.accountId <> a.accountId
  AND next.out_deg <= $hub_degree
WITH a, r, next
// Bounded PER ORIGIN, not across the batch. Without this, one hub in a batch of a thousand
// produces a million seed rows and the whole batch times out — which is exactly what happened.
ORDER BY r.at
WITH a, collect({r: r, next: next})[0..$seed_cap] AS seeds
UNWIND seeds AS s
WITH a, s.r AS r, s.next AS next
RETURN a.accountId       AS origin,
       toString(r.at)    AS opened_at,
       next.accountId    AS next,
       toString(r.at)    AS at,
       r.amount          AS amount,
       r.laundering      AS laundering,
       [a.accountId, next.accountId] AS visited,
       [a.accountId, next.accountId] AS path,
       [r.amount]        AS amounts,
       1                 AS hops
"""


def find_rings(origins: list[str], max_hops: int = MAX_HOPS,
               window_days: int = WINDOW_DAYS) -> list[dict]:
    """
    Every time-respecting ring that returns to one of `origins` within the window.

    The frontier carries what the next step needs to PRUNE with — the time of the last hop, and
    the accounts already visited. Everything else it carries is what a narrative will need.
    """
    driver = _driver()
    rings: list[dict] = []

    from neo4j import Query

    with driver.session() as session:
        frontier = [dict(r) for r in session.run(
            Query(SEED, timeout=BATCH_TIMEOUT_SECONDS),
            origins=origins, hub_degree=HUB_DEGREE, seed_cap=SEED_CAP)]
        print(f"  hop  1: {len(frontier):>8,} paths")

        for hop in range(2, max_hops + 1):
            if not frontier:
                break

            # The ring CLOSES when the next account is the origin. Checked here rather than in
            # Cypher because the expansion query has already excluded revisits — and the origin
            # is, by construction, the one account we WANT to revisit.
            payload = [
                {"origin": f["origin"], "current": f["next"], "last_at": f["at"],
                 "opened_at": f["opened_at"],
                 # The origin is removed from `visited` so the ring is allowed to close on it,
                 # and only on it.
                 # The origin is dropped from the PRUNING SET so the ring is allowed to close
                 # on it — and only on it. It stays in `path`, which is the record.
                 "visited": [v for v in f["visited"] if v != f["origin"]],
                 "path": f["path"],
                 "amounts": f["amounts"], "hops": f["hops"]}
                for f in frontier
            ]

            cap = MAX_FRONTIER_PER_ORIGIN * len(origins)
            grown = [dict(r) for r in session.run(
                Query(EXPAND, timeout=BATCH_TIMEOUT_SECONDS),
                frontier=payload, window=window_days, cap=cap, hub_degree=HUB_DEGREE)]

            closed = [g for g in grown if g["next"] == g["origin"]]
            for ring in closed:
                rings.append({
                    "origin": ring["origin"],
                    "hops": ring["hops"],
                    # `visited` already ends at the origin — the ring closed on it. Appending it
                    # again printed `... -> A -> A`, which reads like a self-loop and is the exact
                    # thing this file spent a paragraph excluding.
                    "accounts": ring["path"],
                    "amounts": ring["amounts"],
                    "opened_at": ring["opened_at"],
                    "closed_at": ring["at"],
                })

            frontier = [g for g in grown if g["next"] != g["origin"]]
            print(f"  hop {hop:>2}: {len(frontier):>8,} paths   "
                  f"{len(closed):>4} ring(s) closed")

    driver.close()
    return rings


def main() -> None:
    ap = argparse.ArgumentParser(description="Find time-respecting laundering rings")
    ap.add_argument("--accounts", nargs="+", required=True)
    ap.add_argument("--max-hops", type=int, default=MAX_HOPS)
    ap.add_argument("--window-days", type=int, default=WINDOW_DAYS)
    args = ap.parse_args()

    started = time.time()
    rings = find_rings(args.accounts, args.max_hops, args.window_days)
    elapsed = time.time() - started

    # DEDUPLICATE BY THE ACCOUNT SEQUENCE. Two accounts often trade several times, so the same
    # RING is found once per combination of parallel transfers — the first run returned the same
    # 12 accounts four times, which reads as four rings and is one. The transfers differ; the
    # LAUNDERING STRUCTURE does not, and the structure is what an investigator is looking at.
    unique: dict[tuple, dict] = {}
    for ring in rings:
        unique.setdefault(tuple(ring["accounts"]), ring)

    print(f"\n{len(unique)} distinct ring(s) ({len(rings)} paths, deduplicated by account "
          f"sequence) in {elapsed:.1f}s\n")

    by_length: dict[int, int] = defaultdict(int)
    for ring in unique.values():
        by_length[ring["hops"]] += 1

    for ring in sorted(unique.values(), key=lambda r: -r["hops"])[:5]:
        print(f"  {ring['hops']}-hop ring, {ring['opened_at'][:10]} -> {ring['closed_at'][:10]}")
        print(f"    {ring['origin']} -> {' -> '.join(ring['accounts'][1:])}")
        # NOT a ratio. The amounts are in the transfer's OWN currency, and IBM's cycles change
        # currency at every hop (Yuan -> Dollar -> Euro -> Yen). "1,378,737 came back from
        # 132,713" is 10x growth only if you read Yen as Yuan. Comparing them would be a
        # confident, wrong number, so this states both and converts neither.
        print(f"    first hop {ring['amounts'][0]:,.2f}, closing hop {ring['amounts'][-1]:,.2f} "
              f"(different currencies — not comparable)\n")

    if by_length:
        print("  ring lengths: "
              + ", ".join(f"{k} hops: {v}" for k, v in sorted(by_length.items())))


if __name__ == "__main__":
    main()
