"""Alerts and customers in a real Postgres: grouping, redelivery, migrations, customer file."""
import threading
from datetime import datetime, timedelta, timezone

import pytest

from case_manager import parties, store
from fincrime_core.contracts.alert import Alert
from tests.factories import decision_event

psycopg2 = pytest.importorskip("psycopg2")

HEADER = "Bank Name,Bank ID,Account Number,Entity ID,Entity Name\n"


def alert(transaction_id, sender="066_MULE_OUT", **overrides) -> Alert:
    return Alert.from_audit_event(decision_event(
        transaction_id=transaction_id, sender_node=sender, **overrides))


def customer_file(tmp_path, *rows):
    path = tmp_path / "accounts.csv"
    path.write_text(HEADER + "".join(f"A Bank,{row}\n" for row in rows))
    return str(path)


def test_everything_on_an_alert_survives_the_round_trip(case_db):
    sent = alert("t1", missing_features=["sender_history"])
    sent.ring = {"hops": 4, "accounts": ["66_MULE_OUT", "77_MULE_IN"]}
    sent.llm_triage = {"summary": "a draft", "citations": []}
    case_id = store.add_alert(sent)

    stored, = store.alerts_of(case_id)
    assert stored.model_dump(exclude={"case_id"}) == sent.model_dump(exclude={"case_id"})


def test_two_alerts_about_one_customer_make_one_case(case_db):
    first, second = store.add_alert(alert("t1")), store.add_alert(alert("t2", risk_score=0.99))
    assert first == second
    assert store.get_row(first)["risk_score"] == 0.99
    assert store.get(first).version == 2, "someone reading the case must learn it changed"


def test_accounts_of_one_customer_share_a_case(case_db, tmp_path):
    parties.load(customer_file(tmp_path, "66,A1,CUST,Corporation #1", "70,B2,CUST,Corporation #1"))
    assert store.add_alert(alert("t1", "066_A1")) == store.add_alert(alert("t2", "0070_B2"))


def test_the_case_is_about_the_receiver_when_only_receiver_rules_fired(case_db):
    gather = [{"rule_id": "GATHER_10", "typology": "GATHER", "weight": 0.3,
               "description": "received from 52 senders", "evidence": {}}]
    case_id = store.add_alert(alert("t1", rule_hits=gather))
    assert store.get(case_id).party_id == "account:77_MULE_IN"


def test_a_redelivered_event_changes_nothing(case_db, sql):
    case_id = store.add_alert(alert("t1"))
    before = store.get_row(case_id)
    assert store.add_alert(alert("t1")) is None
    assert store.get_row(case_id) == before
    assert sql("SELECT count(*) FROM alerts") == [(1,)]


def test_evidence_after_a_finished_case_opens_a_linked_one(case_db, sql):
    first = store.add_alert(alert("t1"))
    sql("UPDATE cases SET status = 'closed', outcome = 'false_positive', closed_at = NOW()")
    second = store.add_alert(alert("t2"))
    assert store.get(second).previous_case_id == first
    assert store.get(first).outcome == "false_positive", "the old verdict stays"
    assert store.add_alert(alert("t1")) is None, "a redelivery must not reopen it"


def test_concurrent_alerts_never_open_two_cases(case_db, sql):
    barrier, errors = threading.Barrier(8), []

    def add(n):
        try:
            barrier.wait()
            store.add_alert(alert(f"t{n}"))
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=add, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert sql("SELECT count(*), (SELECT count(*) FROM alerts) FROM cases") == [(1, 8)]


def test_the_database_itself_refuses_a_second_open_case(case_db, sql):
    store.add_alert(alert("t1"))
    with pytest.raises(psycopg2.errors.UniqueViolation):
        sql("INSERT INTO cases (case_id, party_id, risk_score, evidence_due_at,"
            " evidence_due_reason, due_at, due_reason)"
            " SELECT 'case_x', party_id, 1, NOW(), 'transfer', NOW(), 'transfer' FROM cases")


def test_an_older_transfer_brings_the_deadline_forward(case_db):
    now = datetime.now(timezone.utc)
    case_id = store.add_alert(alert("t1", event_time=now.isoformat(), timestamp=now.isoformat()))
    before = store.get(case_id).due_at
    earlier = (now - timedelta(days=30)).isoformat()
    store.add_alert(alert("t2", event_time=earlier, timestamp=now.isoformat()))
    after = store.get(case_id)
    assert after.due_at < before and after.due_reason == "detection"


def test_an_account_with_two_owners_is_refused(case_db, tmp_path, sql):
    path = customer_file(tmp_path, "66,A1,CUST1,Corporation #1", "066,A1,CUST2,Corporation #2")
    with pytest.raises(ValueError, match="more than one owner"):
        parties.load(path)
    assert sql("SELECT count(*) FROM parties") == [(0,)]


def test_loading_the_customer_file_later_waits_for_open_cases(case_db, tmp_path, sql):
    case_id = store.add_alert(alert("t1", "066_A1"))
    path = customer_file(tmp_path, "66,A1,CUST,Corporation #1", "66,A2,CUST,Corporation #1")

    assert parties.load(path) == {"accounts": 2, "customers": 1, "waiting_for_open_cases": 1}
    assert store.get(case_id).party_id == parties.owner_of("066_A1") == "account:66_A1"

    sql("UPDATE cases SET status = 'closed'")
    assert parties.load(path)["waiting_for_open_cases"] == 0
    assert parties.owner_of("066_A1") == "CUST"
    assert [case["case_id"] for case in parties.profile("CUST")["cases"]] == [case_id]


def test_the_profile_shows_every_account_and_past_case(case_db, tmp_path):
    parties.load(customer_file(tmp_path, "66,A1,CUST,Corporation #1", "70,B2,CUST,Corporation #1"))
    case_id = store.add_alert(alert("t1", "066_A1"))
    profile = parties.profile("CUST")
    assert profile["accounts"] == ["66_A1", "70_B2"] and profile["name"] == "Corporation #1"
    assert [case["case_id"] for case in profile["cases"]] == [case_id]
    assert parties.profile("nobody") is None


def test_only_verdicts_become_labels(case_db, sql):
    for n, outcome in enumerate(("confirmed_laundering", "false_positive", "inconclusive",
                                 "escalated")):
        case_id = store.add_alert(alert(f"t{n}", f"1_A{n}"))
        sql("UPDATE cases SET status = 'closed', outcome = %s, closed_at = NOW()"
            " WHERE case_id = %s", outcome, case_id)
    assert {a.transaction_id: o.value for a, o in store.labelled()} == {
        "t0": "confirmed_laundering", "t1": "false_positive"}


def test_an_old_database_is_upgraded_without_losing_a_verdict(case_db, sql, monkeypatch):
    """Before migration 3 each flagged transfer was a case of its own."""
    sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    old = [m for m in sorted(store.MIGRATIONS.glob("*.sql")) if m.name < "0003"]
    sql("CREATE TABLE schema_migrations (name TEXT PRIMARY KEY,"
        " applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())")
    for path in old:
        sql(path.read_text().replace("%", "%%"))
        sql("INSERT INTO schema_migrations (name) VALUES (%s)", path.name)
    sql("CREATE TABLE case_vectors (case_id TEXT PRIMARY KEY REFERENCES cases(case_id))")
    for n, (sender, status, outcome) in enumerate((
            ("066_A", "open", None), ("66_A", "open", None),
            ("066_A", "closed", "false_positive"), ("70_B", "closed", "confirmed_laundering"))):
        sql("INSERT INTO cases (case_id, transaction_id, sender_node, receiver_node, decision,"
            " risk_score, model_score, rule_score, decided_at, status, outcome)"
            " VALUES (%s, %s, %s, '1_R', 'REVIEW', 0.9, 0.1, 0.2, NOW(), %s, %s)",
            f"case_{n}", f"t{n}", sender, status, outcome)
    sql("INSERT INTO case_vectors VALUES ('case_0')")

    store.init_schema()
    store.init_schema()

    assert sql("SELECT party_id, status, outcome, count(*) FROM cases JOIN alerts USING (case_id)"
               " GROUP BY case_id ORDER BY 1, 2") == [
        ("account:66_A", "closed", "false_positive", 1), ("account:66_A", "new", None, 2),
        ("account:70_B", "closed", "confirmed_laundering", 1)]
    assert sql("SELECT alert_id FROM alert_vectors") == [("case_0",)]
    assert store.add_alert(alert("t0", "066_A")) is None, "an old event redelivered"
