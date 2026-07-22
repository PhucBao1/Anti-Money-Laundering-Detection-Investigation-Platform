"""
The ring is EVIDENCE, not a feature — and the difference is a leak.

A time-respecting triangle is 271x enriched for laundering. Measured, on the full 31.9M-edge
graph. The obvious next move is to hand the model an `in_3cycle` flag and watch the metrics
improve. It would improve them, offline, and it would be a lie.

    A -> B   at t1
    B -> C   at t2
    C -> A   at t3     <- the ring exists only NOW

At t1, when A pays B, the ring does not exist. Nobody knows the money will come home five days
later. Labelling the transfer A->B with `in_3cycle=true` uses information from t3, and serving
cannot compute it — at scoring time the future has not happened.

This is the same class of bug this platform already paid for once with `historical_fraud_rate`,
and it was nearly repeated. So the rule is pinned here:

    the ONLY ring question that is point-in-time valid is "does THIS transfer close one",
    and it is asked AFTER the decision, on the ~12k transfers already flagged — never during
    scoring, and never as a column the model reads.
"""
import ast
import inspect

from libs.features.aml import FEATURE_COLUMNS, GRAPH_FEATURE_COLUMNS
from libs.schemas.pydantic_models.case import Case
from services.case_manager.src import consumer, graph


def _executable(fn) -> str:
    """
    A function's source with the DOCSTRING removed.

    Every prose-hostile assertion in this repo has been written twice, because the first version
    grepped the source and matched the very explanation of the thing it was forbidding. The
    docstrings here name `shortestPath` and `in_3cycle` on purpose — that is what makes them
    useful — so the check has to read past them.
    """
    tree = ast.parse(inspect.getsource(fn)).body[0]
    if (tree.body and isinstance(tree.body[0], ast.Expr)
            and isinstance(tree.body[0].value, ast.Constant)):
        tree.body = tree.body[1:]
    return ast.dump(ast.Module(body=tree.body, type_ignores=[]))


def test_no_ring_column_has_leaked_into_the_model_contract():
    """
    THE test. A single `in_3cycle` column in FEATURE_COLUMNS would be a 271x signal that trains
    beautifully and cannot be served — the model would learn to depend on a fact that, at scoring
    time, has not happened yet.
    """
    forbidden = ("cycle", "ring", "in_2cycle", "in_3cycle", "closes")
    for contract in (FEATURE_COLUMNS, GRAPH_FEATURE_COLUMNS):
        for column in contract:
            assert not any(word in column.lower() for word in forbidden), (
                f"`{column}` is in the model's feature contract. If it means what it sounds like, "
                f"it is future information: a ring does not exist when its first hop is made.")


def test_the_ring_check_asks_only_about_the_past():
    """
    `r.at < datetime($at)` — STRICTLY before, and inside the window. Change that `<` to `<=` and
    the query starts counting the transfer being scored as evidence for itself; drop the bound
    entirely and it reads the future, which is the whole bug.

    Verified against the real 12-hop ring from IBM's answer key: of its twelve hops, EXACTLY ONE
    reports a ring — the last. Every earlier hop correctly says no, because at the moment each of
    them happened the ring did not exist yet.
    """
    for cypher in (graph._RING_SEED, graph._RING_STEP):
        assert "r.at < datetime($at)" in cypher, (
            "the ring walk does not bound its evidence to the past")
        assert "r.at >= datetime($at) - duration" in cypher, (
            "the ring walk has no window; a ring that closes over three weeks is commerce")
        assert "r.at <= datetime($at)" not in cypher, (
            "`<=` would let the transfer being scored count as evidence for itself")

    # And each hop must be later than the last — otherwise the "ring" is just a set of edges that
    # happen to form a cycle, of which there are millions.
    assert "r.at > datetime(f.last_at)" in graph._RING_STEP


def test_the_return_path_is_one_hop_shorter_than_the_ring():
    """
    A 12-hop RING has an 11-hop RETURN PATH. The first version defaulted to MAX_HOPS (10, the
    INTERACTIVE ceiling) and cut off, by exactly one hop, the ring it was written to find — and it
    reported "no ring" from the very transfer that closes it, with no error.
    """
    assert graph.RETURN_PATH_HOPS == 11
    assert inspect.signature(graph.closes_a_ring).parameters["max_hops"].default \
        is graph.RETURN_PATH_HOPS


def test_the_check_does_not_use_shortest_path():
    """
    `shortestPath(...) WHERE <time constraints>` finds the shortest path by HOP COUNT and only then
    applies the predicate. If that path is not time-respecting it returns NOTHING — it does not go
    looking for a longer one that is. Against the real ring it reported "no", and one hop of it
    took 26.7 SECONDS. The frontier walk answers the same question in 152ms.
    """
    # The CODE, not the prose. The docstring names shortestPath precisely in order to explain why
    # it is gone — and a text search that cannot tell a comment from a statement finds the very
    # string it is checking for. That trap has now been walked into three times in this repo.
    assert "shortestPath" not in _executable(graph.closes_a_ring), (
        "shortestPath applies the time predicate AFTER choosing the path, and silently returns "
        "nothing when the shortest path is not the time-respecting one")
    for cypher in (graph._RING_SEED, graph._RING_STEP):
        assert "shortestPath" not in cypher


def test_the_ring_check_is_not_on_the_scoring_path():
    """
    The query takes about a second; the scoring budget is four milliseconds. It belongs on the
    ~12,000 transfers the model already flagged, after the payment has been decided — not on all
    31.9M, and not while a customer waits.
    """
    import services.model_serving.src.services.ensemble_service as scoring
    import services.model_serving.src.services.inference_service as inference

    for module in (scoring, inference):
        source = inspect.getsource(module)
        assert "graph" not in [n.name.split(".")[-1]
                               for n in ast.walk(ast.parse(source))
                               if isinstance(n, ast.alias)], (
            f"{module.__name__} imports the graph. A 1-second query has no business in a 4ms "
            f"scoring path.")


def test_a_case_can_carry_a_ring_and_does_not_require_one():
    """Most flagged transfers close no ring. The field is evidence, not a schema requirement."""
    event = {
        "transaction_id": "t1", "sender_node": "A", "receiver_node": "B",
        "decision": "REVIEW", "risk_score": 0.9,
        "scores": {"model_score": 0.01, "rule_score": 1.0},
        "rule_hits": [], "top_features": [], "feature_snapshot": {},
        "timestamp": "2022-09-06T13:24:00+00:00", "event_type": "audit",
    }
    case = Case.from_audit_event(event)
    assert case.ring is None

    case.ring = {"hops": 12, "days": 5, "accounts": ["A", "B", "C", "A"]}
    assert case.ring["hops"] == 12


def test_a_dead_graph_does_not_lose_the_case(monkeypatch):
    """
    The ring is an ENRICHMENT. If Neo4j is down, the case still opens with the model's score and
    the rules' evidence. A compliance record with one field missing is a record; one that was never
    written is a hole.
    """
    def explode(**kwargs):
        raise ConnectionError("neo4j is down")

    monkeypatch.setattr(graph, "closes_a_ring", explode)

    event = {"sender_node": "A", "receiver_node": "B", "timestamp": "2022-09-06T13:24:00+00:00",
             "transaction_id": "t1"}
    assert consumer.enrich_with_ring(event) is None      # no exception escapes


def test_the_closing_hop_is_added_back_to_the_path():
    """
    The graph is asked for the path BACK (receiver -> ... -> sender). The transfer being scored is
    the hop that closes it, and it is not in that path — so a narrative built from the query alone
    would be missing the very transfer it is about.
    """
    # Behaviour, not source. Reading the AST for a `+ 1` was fragile the moment ast.dump chose
    # single quotes — and a test that pins the SHAPE of the code rather than what it DOES is a
    # test that breaks on a rename and passes on a bug.
    path_back = {
        "accounts": ["B", "C", "A"],     # receiver -> ... -> sender
        "amounts": [10.0, 20.0, 30.0],
        "hops": 3,
        "opened": "2022-09-01T00:19:00Z",
        "days": 5,
    }
    ring = graph._as_ring(sender="A", receiver="B", at="2022-09-06T13:24:00Z", path=path_back)

    # The transfer being scored is the hop that CLOSES the ring, and the graph was not asked about
    # it — it was asked for the path back. A narrative built from the query alone would be missing
    # the very transfer it is about.
    assert ring["accounts"] == ["A", "B", "C", "A"]
    assert ring["hops"] == 4                        # 3 hops back, plus this one
    assert ring["closing_hop"] == "A -> B"
    assert ring["days"] == 5
