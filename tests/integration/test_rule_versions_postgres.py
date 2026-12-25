"""The life of a rule version, against a real Postgres."""
import psycopg2
import pytest

from case_manager import audit, rules, simulation
from case_manager.auth import Role, User
from case_manager.workflow import Forbidden, Invalid, Refused
from fincrime_core.rules import BUILT_IN, Edits, RuleEdit

THU, BINH = (User(f"id-{n}", n, frozenset({Role.DETECTION_MANAGER})) for n in ("thu", "binh"))
LAN = User("id-lan", "lan", frozenset({Role.INVESTIGATOR}))
STRICTER = Edits(rules={"SCATTER_10": RuleEdit(thresholds={"distinct_receivers_1h": 20})})


@pytest.fixture
def published(case_db, monkeypatch):
    seen = []
    monkeypatch.setattr(simulation, "compare", lambda *_: {"alerts": {}})
    monkeypatch.setattr(rules, "publish", lambda dsn=None: seen.append(rules.active().version))
    rules.ensure_first()
    return seen


def pending(by=THU):
    row = rules.draft(1, by)
    row = rules.edit(row["version"], row["revision"], STRICTER, by)
    row = rules.simulate(row["version"], row["revision"], by)
    return rules.submit(row["version"], row["revision"], "too many alerts", by)


def test_starting_twice_leaves_one_first_version(published):
    rules.ensure_first()
    assert [v["status"] for v in rules.versions()] == ["active"]
    assert rules.active().rules == BUILT_IN


def test_from_a_draft_to_the_rules_in_force(published):
    row = pending()
    row = rules.approve(row["version"], row["revision"], BINH)

    assert (row["status"], row["approved_by"]) == ("active", "binh")
    assert rules.active().rules.rules[0].conditions[0].value == 20
    assert {v["version"]: v["status"] for v in rules.versions()} == {2: "active", 1: "retired"}
    assert published == [2]


def test_nobody_approves_what_they_worked_on(published, sql):
    row = rules.draft(1, THU)
    row = rules.edit(row["version"], row["revision"], STRICTER, BINH)
    row = rules.simulate(row["version"], row["revision"], BINH)
    row = rules.submit(row["version"], row["revision"], "why", BINH)
    for author in (THU, BINH):
        with pytest.raises(Forbidden):
            rules.approve(row["version"], row["revision"], author)
    assert {e["actor"] for e in audit.denials()} == {"thu", "binh"}
    with pytest.raises(psycopg2.errors.CheckViolation):
        sql("UPDATE rule_versions SET approved_by_id = 'id-thu' WHERE version = 2")


def test_an_edit_voids_the_simulation(published):
    row = rules.draft(1, THU)
    row = rules.simulate(row["version"], row["revision"], THU)
    row = rules.edit(row["version"], row["revision"], STRICTER, THU)
    assert (row["status"], row["simulation"]) == ("draft", None)
    with pytest.raises(Refused, match="not possible"):
        rules.submit(row["version"], row["revision"], "why", THU)


def test_a_simulation_against_older_rules_does_not_count(published):
    first, second = pending(), pending()
    rules.approve(first["version"], first["revision"], BINH)
    with pytest.raises(Refused) as refusal:
        rules.approve(second["version"], second["revision"], BINH)
    assert refusal.value.code == "simulate_again"
    assert rules.active().version == first["version"]


def test_a_returned_version_can_be_fixed_and_an_old_one_brought_back(published):
    row = pending()
    row = rules.send_back(row["version"], row["revision"], "say why", BINH)
    assert (row["status"], row["return_reason"]) == ("draft", "say why")
    row = rules.simulate(row["version"], row["revision"], THU)
    row = rules.submit(row["version"], row["revision"], "fewer alerts", THU)
    rules.approve(row["version"], row["revision"], BINH)

    back = rules.draft(1, THU)
    back = rules.simulate(back["version"], back["revision"], THU)
    back = rules.submit(back["version"], back["revision"], "roll back", THU)
    rules.approve(back["version"], back["revision"], BINH)
    assert rules.active().rules == BUILT_IN and rules.active().version == 3


def test_refusals(published):
    row = rules.draft(1, THU)
    version, revision = row["version"], row["revision"]
    with pytest.raises(Forbidden):
        rules.edit(version, revision, STRICTER, LAN)
    with pytest.raises(Invalid):
        rules.edit(version, revision, Edits(rules={"NOPE": RuleEdit(weight=0)}), THU)
    with pytest.raises(Refused) as stale:
        rules.edit(version, revision - 1, STRICTER, THU)
    assert stale.value.code == "stale"
    row = rules.simulate(version, revision, THU)
    with pytest.raises(Refused) as same:
        rules.submit(version, row["revision"], "why", THU)
    assert same.value.code == "no_change"


def test_the_database_keeps_old_versions_as_they_were(published, sql):
    for statement in ("UPDATE rule_versions SET rules = '{}' WHERE version = 1",
                      "DELETE FROM rule_versions"):
        with pytest.raises(psycopg2.errors.RaiseException):
            sql(statement)


def test_an_unreachable_store_does_not_undo_an_approval(case_db, monkeypatch):
    rules.ensure_first()
    monkeypatch.setenv("REDIS_HOST", "127.0.0.1")
    monkeypatch.setenv("REDIS_PORT", "1")
    assert rules.publish() is False
