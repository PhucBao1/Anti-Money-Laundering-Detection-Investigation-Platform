"""
store.py, against a real Postgres — the round-trip test_case_store.py's docstring promised and
never shipped.

WHY THIS EXISTS
---------------
`ring` and `llm_triage` are set on the in-memory `Case` in consumer.py's handle(), but the SCHEMA
and the upsert() INSERT never listed them — psycopg2 silently drops attributes upsert() does not
ask for. A grounded, verified LLM write-up was computed, graded, and then thrown away on the way
into the database. The unit tests in tests/unit/test_case_store.py cannot catch this: they
monkeypatch store.upsert entirely, so the actual SQL never ran. Only a real INSERT then SELECT
would have shown `llm_triage` coming back None.
"""
import os
from datetime import datetime, timezone

import pytest

psycopg2 = pytest.importorskip("psycopg2")

DSN = os.getenv("CASES_DSN", "postgresql://admin:password@localhost:5433/fraud_cases")

pytestmark = pytest.mark.skipif(
    not os.getenv("CASES_DSN") and os.getenv("CI") == "true",
    reason="no CASES_DSN in CI; run a local Postgres and set CASES_DSN to exercise this")


@pytest.fixture
def db():
    from services.case_manager.src import store

    try:
        conn = psycopg2.connect(DSN)
        conn.close()
    except Exception as exc:                                  # pragma: no cover
        pytest.skip(f"Postgres unreachable at {DSN}: {exc}")

    store.init_schema(DSN)
    yield store
    with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM cases WHERE case_id LIKE 'test_roundtrip_%'")
        conn.commit()


def _case(**overrides):
    from libs.schemas.pydantic_models.case import Case

    base = dict(
        case_id="test_roundtrip_001",
        transaction_id="test_roundtrip_txn_001",
        sender_node="10_TEST_SRC",
        receiver_node="20_TEST_DST",
        decision="BLOCK",
        risk_score=0.99,
        model_score=0.9,
        rule_score=0.2,
        decided_at=datetime.now(timezone.utc),
    )
    base.update(overrides)
    return Case(**base)


def test_ring_and_llm_triage_survive_a_real_round_trip(db):
    """
    The exact gap that made it to production: both fields set on the object, both readable
    back out unchanged. A test that only checks upsert()'s return value would have passed
    the whole time this was broken — it has to read the row back.
    """
    case = _case(
        ring={"hops": 4, "days": 2, "accounts": ["10_TEST_SRC", "20_TEST_DST", "10_TEST_SRC"]},
        llm_triage={"summary": "test narrative", "citations": ["evidence.rule_hits[0]"]})

    assert db.upsert(case) is True

    stored = db.get(case.case_id)
    assert stored is not None
    assert stored.ring == case.ring
    assert stored.llm_triage == case.llm_triage


def test_a_case_with_neither_still_opens(db):
    """The common path: most cases have no ring (no closing hop) and no write-up (LLM_ENABLED
    off, or the model gave up). Neither field may be required by the schema."""
    case = _case(case_id="test_roundtrip_002", transaction_id="test_roundtrip_txn_002")

    assert db.upsert(case) is True

    stored = db.get(case.case_id)
    assert stored.ring is None
    assert stored.llm_triage is None


def test_the_transfer_and_missing_inputs_survive_the_round_trip(db):
    from libs.schemas.pydantic_models.case import Case
    from tests.factories import decision_event

    case = Case.from_audit_event(decision_event(
        transaction_id="test_roundtrip_txn_003", missing_features=["sender_history"]))
    case.case_id = "test_roundtrip_003"
    assert db.upsert(case) is True

    frozen = ("model_risk", "model_score", "rule_score", "event_time", "amount_paid",
              "pay_currency", "amount_received", "recv_currency", "payment_format",
              "missing_features", "rule_hits", "top_features", "decided_at")
    stored = db.get(case.case_id)
    assert {f: getattr(stored, f) for f in frozen} == {f: getattr(case, f) for f in frozen}


def test_migrations_run_once_and_upgrade_an_old_database(db):
    """The schema was one CREATE TABLE IF NOT EXISTS, so new columns never reached old tables."""
    with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
        cur.execute("DROP TABLE schema_migrations")
        cur.execute("ALTER TABLE cases DROP COLUMN amount_paid")
    db.init_schema(DSN)
    db.init_schema(DSN)
    with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM schema_migrations")
        assert cur.fetchone()[0] == len(list(db.MIGRATIONS.glob("*.sql")))
        cur.execute("SELECT amount_paid FROM cases LIMIT 1")
