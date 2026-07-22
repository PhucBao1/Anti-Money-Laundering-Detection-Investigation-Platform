"""
The Cypher, read as text — because the clause that matters cannot fail loudly.

Every ring query in services/case_manager/src/graph.py carries one condition:

    ALL(i IN range(...) WHERE relationships(path)[i].at < relationships(path)[i + 1].at)

Money moves forward. A path whose hops are not in increasing time order is not a ring — it is a
coincidence of who-paid-whom, and in a 2.07M-account graph there are millions of those. Delete
that line and every query still runs, still returns paths, still looks correct, and reports that
rings are everywhere and mean nothing. Which would be true of the thing it measured, and false
of the thing it was asked.

That is a bug with no symptom, so it is pinned here, in a test that needs no database.
"""
import inspect
import re

import pytest

from services.case_manager.src import graph


def _cypher(fn) -> str:
    """The query text, from the function's source."""
    return inspect.getsource(fn)


RING_QUERIES = [graph.cycles_through, graph.layering_chains, graph.shortest_path_between]


@pytest.mark.parametrize("fn", RING_QUERIES, ids=lambda f: f.__name__)
def test_every_path_query_is_time_respecting(fn):
    source = _cypher(fn)
    assert "_FORWARD_IN_TIME" in source, (
        f"{fn.__name__} walks a path without asserting the hops move FORWARD in time. It will "
        f"return every pair of companies that trade in both directions, call them laundering "
        f"rings, and be wrong in a way that produces no error.")


def test_the_time_clause_actually_compares_consecutive_hops():
    """
    And the clause itself must be right. `[i].at < [i+1].at` over every adjacent pair — not
    `first < last`, which a three-hop path can satisfy while its middle hop runs backwards.
    """
    clause = graph._FORWARD_IN_TIME
    assert "ALL(" in clause
    assert "relationships(path)[i].at < relationships(path)[i + 1].at" in clause
    assert "range(0, size(relationships(path)) - 2)" in clause


@pytest.mark.parametrize("fn", RING_QUERIES, ids=lambda f: f.__name__)
def test_every_traversal_is_bounded(fn):
    """
    A 12-hop walk through the hub that reached 5,229 counterparties in an hour does not come
    back. An investigation endpoint that hangs is worse than one that says no — an analyst
    retries it, and an agent retries it in a loop.

    `[:PAID*]` and `[:PAID*2..]` are both unbounded. What is required is an upper bound, and
    the bound must come from MAX_HOPS rather than from whatever the caller asked for.
    """
    source = _cypher(fn)

    patterns = re.findall(r"PAID\*([^\]]*)\]", source)
    assert patterns, f"{fn.__name__} does not traverse PAID at all"

    for pattern in patterns:
        assert ".." in pattern, f"{fn.__name__}: `[:PAID*{pattern}]` has no range"
        upper = pattern.split("..", 1)[1].strip()
        assert upper, (
            f"{fn.__name__}: `[:PAID*{pattern}]` has an OPEN upper bound — the traversal will "
            f"walk until the transaction timeout, through a hub with 5,229 counterparties.")
        assert "MAX_HOPS" in upper or upper.isdigit(), (
            f"{fn.__name__}: the upper bound `{upper}` is not clamped by MAX_HOPS, so a caller "
            f"can pass ?max_hops=40 and take the graph store down.")


def test_the_hop_ceiling_cannot_be_raised_from_a_query_string():
    """
    `max_hops` is a request parameter. Without a ceiling, `?max_hops=40` is a denial of service
    that any caller can perform, and the API takes the graph store down with it.
    """
    source = inspect.getsource(graph.cycles_through)
    assert "min(max_hops, MAX_HOPS)" in source

    # 10, measured. On the real graph a naive `[:PAID*2..12]` takes 32 seconds and times out —
    # Cypher builds every path before applying the WHERE, and at an average out-degree of 15 that
    # is 15^12 paths. 11 hops takes 6s; 10 takes 2.3s. Rings longer than that exist (IBM plants
    # CYCLE to exactly 12 hops) and are found by pipelines/graph/find_rings.py, which prunes
    # DURING expansion — but that is a batch job, and this is a request path.
    assert graph.MAX_HOPS == 10, (
        "the interactive ceiling is a MEASUREMENT, not a preference: 11 hops is 6s and 12 hops "
        "does not return")


def test_a_ring_is_ranked_by_how_much_money_came_back():
    """
    The ordering IS the product. Most rings in this graph are commerce, so returning them
    unordered buries the one that matters. A ring that returns 3% of what left is a coincidence;
    one that returns 94% is a laundering cycle paying its fees along the way.
    """
    source = inspect.getsource(graph.cycles_through)
    assert "returned_ratio" in source
    assert "ORDER BY returned_ratio DESC" in source


def test_the_narrative_states_what_happened_not_what_was_scored():
    """
    The reason the graph store exists. A model says "0.94" and there is nothing to file. A SAR
    needs the money, the accounts, the time, and the path — and every one of those has to come
    from the graph, not from a language model, because a language model asked to fill in evidence
    will fill it in.
    """
    source = inspect.getsource(graph._narrate)
    for fact in ("amount_out", "amount_back", "returned_ratio", "days", "accounts"):
        assert fact in source, f"the narrative does not state {fact}"
    assert "->" in source, "the narrative does not name the path"
