"""
Semantic memory and tracing — the two pieces that finish the LLM layer.

Neither touches Postgres in these tests: the fuzzy render is pure, and the trace's persistence is
stubbed. What is pinned is the design that makes them trustworthy — the render embeds SHAPE not
identity, and both degrade to nothing when their backend is gone.
"""
import pytest

from services.case_manager.src import semantic, trace

RING = {"hops": 12, "days_open": 5, "amounts": [132713.46, 18264.20]}
PACK_A = {
    "case_id": "a", "decision": "REVIEW",
    "model": {"risk_percentile": 0.997},
    "rules": [{"typology": "SCATTER"}, {"typology": "GATHER"}],
    "ring": RING,
    "top_features": [{"feature": "dst_amt_cum"}],
}


# ---- what gets embedded ----------------------------------------------------------------

def test_the_render_describes_the_shape_not_the_accounts():
    """
    THE point of the fuzzy tier: a mule that scatters and closes a ring resembles another mule that
    does, though every account id differs. So the render must NOT contain account ids — otherwise it
    would only ever retrieve the same accounts, which is what the EXACT tier already does, better.
    """
    text = semantic.render(PACK_A)

    assert "SCATTER" in text and "GATHER" in text
    assert "ring" in text
    assert "0121523" not in text          # no account ids
    # amounts are bucketed to an order of magnitude, so ~130k and ~180k render alike
    assert "1e5" in text


def test_two_cases_with_the_same_shape_render_almost_identically():
    """Different accounts, different exact amounts, same STRUCTURE -> the retrieval key is the same."""
    pack_b = {
        "case_id": "b", "decision": "REVIEW",
        "model": {"risk_percentile": 0.991},
        "rules": [{"typology": "GATHER"}, {"typology": "SCATTER"}],   # order flipped
        "ring": {"hops": 12, "days_open": 5, "amounts": [155000.0, 20000.0]},  # different amounts
        "top_features": [{"feature": "dst_amt_cum"}],
    }
    # The rule set is sorted in render(), so order does not matter, and both bucket to ~1e5.
    assert semantic.render(PACK_A) == semantic.render(pack_b)


def test_a_ringless_low_risk_case_renders_differently():
    plain = {"case_id": "c", "decision": "REVIEW", "model": {"risk_percentile": 0.2},
             "rules": [], "top_features": []}
    assert semantic.render(plain) != semantic.render(PACK_A)
    assert "no rules fired" in semantic.render(plain)


# ---- graceful degradation --------------------------------------------------------------

def test_similarity_returns_nothing_when_the_embedding_server_is_down(monkeypatch):
    """A case with no similar-case lookup is a case; one that never opened is a hole."""
    monkeypatch.setattr(semantic, "_embed", lambda text: (_ for _ in ()).throw(ConnectionError()))
    assert semantic.similar_cases(PACK_A) == []


def test_indexing_failure_does_not_raise(monkeypatch):
    monkeypatch.setattr(semantic, "_embed", lambda text: (_ for _ in ()).throw(ConnectionError()))
    assert semantic.index("a", PACK_A) is False


# ---- tracing ---------------------------------------------------------------------------

def test_a_trace_records_attempts_and_grounding(monkeypatch):
    monkeypatch.setattr(trace, "connect",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no db")))

    with trace.Trace("case_1", model="qwen2.5") as t:
        t.record(attempts=2, grounded=True, rejections=["draft 1 named X"])

    assert t.attempts == 2
    assert t.grounded is True
    assert t.rejections == ["draft 1 named X"]


def test_a_trace_is_written_even_when_the_investigation_crashes(monkeypatch):
    """A crashed investigation is exactly the one worth a trace. The context manager must not
    swallow the exception, but must still record."""
    monkeypatch.setattr(trace, "connect",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no db")))

    with pytest.raises(ValueError):
        with trace.Trace("case_2", model="m") as t:
            t.record(attempts=1, grounded=False, rejections=[])
            raise ValueError("boom")           # the investigation crashed
    # no assertion on persistence (stubbed); the point is the exception propagated, not suppressed


def test_recording_a_trace_never_breaks_the_investigation(monkeypatch):
    """The DB is down. The trace logs and moves on — it does not take the case with it."""
    monkeypatch.setattr(trace, "connect",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down")))
    # entering and exiting must not raise
    with trace.Trace("case_3", model="m") as t:
        t.record(attempts=1, grounded=True, rejections=[])


def test_a_discarded_draft_is_counted_for_the_alert(monkeypatch):
    from services.case_manager.src import llm, trace

    def unreachable():
        raise ConnectionError

    monkeypatch.setattr(trace, "connect", unreachable)
    before = llm.LLM_UNGROUNDED._value.get()
    with trace.Trace("case_4", model="m") as t:
        t.record(attempts=3, grounded=False, rejections=["invented amount"])
    assert llm.LLM_UNGROUNDED._value.get() == before + 1
