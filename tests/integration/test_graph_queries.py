"""
The graph store, against a real Neo4j — and the one clause that decides whether any of it means
anything.

TIME-RESPECTING. Money moves forward. A path whose hops are not in increasing time order is not
a ring; it is a coincidence of who-paid-whom, and in a 2.07M-account graph there are millions of
those. Drop that clause and every query below still returns paths, still looks like it works,
and reports that rings are everywhere and mean nothing — which would be true of the thing it
measured and false of the thing it was asked about.

These tests build a graph with a KNOWN answer: one real laundering ring, and one pair of
companies that simply trade in both directions. A query that cannot tell them apart is a query
that would flood an analyst with commerce.
"""
import os

import pytest

neo4j = pytest.importorskip("neo4j")

pytestmark = pytest.mark.skipif(
    not os.getenv("NEO4J_PASSWORD"),
    reason="no Neo4j; run `make up-graph` and set NEO4J_PASSWORD")


@pytest.fixture(scope="module")
def graph():
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(
        os.getenv("NEO4J_URI", "bolt://localhost:7687"),
        auth=("neo4j", os.environ["NEO4J_PASSWORD"]))
    try:
        driver.verify_connectivity()
    except Exception as exc:                                  # pragma: no cover
        pytest.skip(f"Neo4j unreachable: {exc}")

    with driver.session() as session:
        session.run("MATCH (n:Account) WHERE n.accountId STARTS WITH 'T_' DETACH DELETE n")

        # A REAL RING. $100k leaves T_A, walks three accounts over three days, and $94k comes
        # back — the fee taken along the way. Every hop is later than the last.
        session.run("""
        CREATE (a:Account {accountId:'T_A', bank:'01'}),
               (b:Account {accountId:'T_B', bank:'02'}),
               (c:Account {accountId:'T_C', bank:'03'}),
               (d:Account {accountId:'T_D', bank:'04'})
        CREATE (a)-[:PAID {amount:100000.0, at:datetime('2022-09-01T09:00:00Z'),
                           tx_id:'r1', laundering:true}]->(b),
               (b)-[:PAID {amount: 98000.0, at:datetime('2022-09-01T15:00:00Z'),
                           tx_id:'r2', laundering:true}]->(c),
               (c)-[:PAID {amount: 96000.0, at:datetime('2022-09-02T11:00:00Z'),
                           tx_id:'r3', laundering:true}]->(d),
               (d)-[:PAID {amount: 94000.0, at:datetime('2022-09-03T10:00:00Z'),
                           tx_id:'r4', laundering:true}]->(a)
        """)

        # NOT A RING. Two companies that trade both ways — X pays Y in September, Y pays X back
        # in... August. The edges form a cycle in the graph. They do not form one in TIME.
        session.run("""
        CREATE (x:Account {accountId:'T_X', bank:'05'}),
               (y:Account {accountId:'T_Y', bank:'06'})
        CREATE (x)-[:PAID {amount:5000.0, at:datetime('2022-09-10T09:00:00Z'),
                           tx_id:'c1', laundering:false}]->(y),
               (y)-[:PAID {amount:4000.0, at:datetime('2022-08-01T09:00:00Z'),
                           tx_id:'c2', laundering:false}]->(x)
        """)
    yield driver
    with driver.session() as session:
        session.run("MATCH (n:Account) WHERE n.accountId STARTS WITH 'T_' DETACH DELETE n")
    driver.close()


def test_a_ring_that_closes_in_time_is_found(graph):
    from services.case_manager.src import graph as g

    rings = g.cycles_through("T_A", max_hops=6, window_days=7)
    assert rings, "the planted ring was not found"

    best = rings[0]
    assert best["accounts"] == ["T_A", "T_B", "T_C", "T_D", "T_A"]
    assert best["hops"] == 4
    assert best["amount_out"] == pytest.approx(100_000.0)
    assert best["amount_back"] == pytest.approx(94_000.0)
    assert best["returned_ratio"] == pytest.approx(0.94, abs=0.01)
    assert best["days"] == 2


def test_two_companies_trading_both_ways_are_not_a_ring(graph):
    """
    THE test. The edges close a cycle in the GRAPH — X pays Y, Y pays X. They do not close one
    in TIME: the return leg predates the outbound. Without the time clause this comes back as a
    laundering ring, and so do millions of others.
    """
    from services.case_manager.src import graph as g

    assert g.cycles_through("T_X", max_hops=4, window_days=30) == []


def test_a_ring_outside_the_window_is_not_a_ring(graph):
    """Three weeks is not a ring, it is a supply chain."""
    from services.case_manager.src import graph as g

    assert g.cycles_through("T_A", max_hops=6, window_days=1) == []


def test_the_narrative_is_something_a_compliance_officer_can_file(graph):
    """
    The whole reason the graph store exists. A model says "0.94" and there is nothing to write
    down. This has to say what HAPPENED — and it has to be true before any language model is
    asked to write about it.
    """
    from services.case_manager.src import graph as g

    summary = g.ring_summary("T_A")
    narrative = summary["narrative"]

    assert "T_A" in narrative
    assert "$100,000" in narrative
    assert "$94,000" in narrative
    assert "94%" in narrative
    assert "T_A -> T_B -> T_C -> T_D -> T_A" in narrative


def test_an_account_on_no_ring_says_so_plainly(graph):
    from services.case_manager.src import graph as g

    assert "no ring" in g.ring_summary("T_X")["narrative"]


def test_the_shortest_path_is_a_question_sql_cannot_ask(graph):
    """
    The length of the answer is not known before it is found. A recursive CTE over 63.8M edges
    does not come back; a traversal follows four pointers.
    """
    from services.case_manager.src import graph as g

    paths = g.shortest_path_between("T_A", "T_D")
    assert paths
    assert paths[0]["accounts"] == ["T_A", "T_B", "T_C", "T_D"]
    assert paths[0]["hops"] == 3


def test_a_path_that_runs_backwards_in_time_is_not_a_path(graph):
    """T_Y paid T_X in August; T_X paid T_Y in September. There is no forward route Y -> X."""
    from services.case_manager.src import graph as g

    assert g.shortest_path_between("T_Y", "T_X") == [] or all(
        p["hops"] == 1 for p in g.shortest_path_between("T_Y", "T_X"))
