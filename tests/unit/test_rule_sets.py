"""Rules as data: what may be changed, and that the replay agrees with live scoring."""
import json
import random
import threading
import time
from types import SimpleNamespace

import duckdb
import pytest
from pydantic import ValidationError

from case_manager import simulation
from fincrime_core.rules import (BUILT_IN, FIELDS, Condition, Edits, PublishedRules, RuleEdit,
                                 RuleSet)
from model_serving.services import rules_engine


def edit(rule_id, **change):
    return Edits(rules={rule_id: RuleEdit(**change)})


def test_a_threshold_a_weight_and_a_switch_can_be_changed():
    changed = BUILT_IN.edited(Edits(alert_at=0.5, rules={
        "SCATTER_10": RuleEdit(thresholds={"distinct_receivers_1h": 20}, weight=0.6),
        "GATHER_10": RuleEdit(enabled=False)}))
    velocity = {"distinct_receivers_1h": 15, "distinct_senders_1h": 99}
    transaction = SimpleNamespace(amount_paid=1.0)

    assert [h.rule_id for h in changed.evaluate(transaction, {"src_outdeg": 1}, velocity)[1]] \
        == ["SCATTER_5"]
    velocity["distinct_receivers_1h"] = 20
    score, (hit,) = changed.evaluate(transaction, {"src_outdeg": 1}, velocity)
    assert score == 0.6 and hit.evidence == {"distinct_receivers_1h": 20, "threshold": 20}
    assert BUILT_IN.rules[0].weight == 0.3


@pytest.mark.parametrize("edits", [
    edit("NOT_A_RULE", weight=0.1),
    edit("SCATTER_10", thresholds={"tx_count_1h": 3}),
    edit("NEW_ACCOUNT_LARGE", thresholds={"src_outdeg": 5}),      # what the rule means
    edit("SCATTER_10", thresholds={"distinct_receivers_1h": -1}),
])
def test_anything_else_is_refused(edits):
    with pytest.raises(ValueError):
        BUILT_IN.edited(edits)


@pytest.mark.parametrize("make", [
    lambda: RuleEdit(weight=1.5),
    lambda: RuleEdit(thresholds={"tx_count_1h": float("nan")}),
    lambda: Edits(alert_at=0),
    lambda: Edits(note="x"),
    lambda: Condition(field="is_laundering", compare=">", value=0),
    lambda: Condition(field="tx_count_1h", compare="!=", value=0),
    lambda: RuleSet(alert_at=0.8, rules=[BUILT_IN.rules[1]]),     # its `unless` is missing
])
def test_a_document_that_makes_no_sense_is_not_accepted(make):
    with pytest.raises(ValidationError):
        make()


def test_a_rule_set_survives_storage():
    assert RuleSet.model_validate(json.loads(BUILT_IN.model_dump_json())) == BUILT_IN


def test_the_replay_flags_exactly_what_live_scoring_would(tmp_path, monkeypatch):
    draw = random.Random(7).choice
    rows = [{"src_outdeg": draw([0, 3]), "self_loop": draw([0, 1]), "same_currency": draw([0, 1]),
             "distinct_receivers_1h": draw([0, 4, 5, 9, 10, 30]),
             "distinct_senders_1h": draw([0, 9, 10]), "tx_count_1h": draw([0, 5, 19, 20]),
             "cross_bank_ratio_1h": draw([0.0, 0.8, 1.0]),
             "total_amount_1h": draw([0.0, 1e6, 2e6]), "amount_paid": draw([5.0, 1e5, 2e5])}
            for _ in range(600)]
    assert set(rows[0]) == set(FIELDS)
    path = tmp_path / "history.parquet"
    lines = tmp_path / "rows.json"
    lines.write_text("\n".join(json.dumps(
        {**row, "chain": i % 40 if i % 3 == 0 else None, "typology": "STACK", "sender": i % 11,
         "laundering": i % 3 == 0, "day": f"2022-09-0{1 + i % 2}"}) for i, row in enumerate(rows)))
    duckdb.execute(f"COPY (SELECT * REPLACE (CAST(day AS DATE) AS day) FROM read_json('{lines}'))"
                   f" TO '{path}' (FORMAT parquet)")
    monkeypatch.setenv("RULE_HISTORY_PATH", str(path))

    proposed = BUILT_IN.edited(Edits(alert_at=0.7, rules={
        "SCATTER_10": RuleEdit(thresholds={"distinct_receivers_1h": 20}),
        "BURST_VOLUME": RuleEdit(enabled=False)}))
    result = simulation.compare(BUILT_IN, proposed)

    def live(rules):
        scored = [rules.evaluate(SimpleNamespace(amount_paid=r["amount_paid"]), r, r) for r in rows]
        flagged = [i for i, (score, _) in enumerate(scored) if score >= rules.alert_at]
        fired = {rule.rule_id: sum(rule.rule_id in {h.rule_id for h in hits} for _, hits in scored)
                 for rule in rules.rules}
        return flagged, fired

    (before, fired_before), (after, fired_after) = live(BUILT_IN), live(proposed)
    assert before and after and before != after
    assert result["alerts"] == {"current": len(before), "proposed": len(after)}
    assert result["senders"] == {"current": len({i % 11 for i in before}),
                                 "proposed": len({i % 11 for i in after})}
    assert {r["rule_id"]: (r["current"], r["proposed"]) for r in result["by_rule"]} \
        == {name: (fired_before[name], fired_after[name]) for name in fired_before}
    chains = [{i % 40 for i in side if i % 3 == 0} for side in (before, after)]
    assert (result["chains"]["lost"], result["chains"]["gained"]) \
        == (len(chains[0] - chains[1]), len(chains[1] - chains[0]))


class TestScoringReload:
    @pytest.fixture(autouse=True)
    def fresh(self, monkeypatch):
        monkeypatch.setattr(rules_engine, "_current", PublishedRules(version=0, rules=BUILT_IN))

    def store(self, monkeypatch, answer):
        def get(_):
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(rules_engine, "redis_client", SimpleNamespace(get=get))

    def test_a_new_version_is_picked_up_and_kept_through_an_outage(self, monkeypatch):
        rules = BUILT_IN.edited(edit("SCATTER_10", weight=0.9))
        self.store(monkeypatch, PublishedRules(version=4, rules=rules).model_dump_json())
        rules_engine.reload()
        assert rules_engine.current_rules().version == 4
        for broken in (ConnectionError("down"), None, "{", '{"version": 5, "rules": {}}'):
            self.store(monkeypatch, broken)
            rules_engine.reload()
            assert rules_engine.current_rules().rules == rules

    def test_a_slow_store_does_not_hold_up_a_payment(self, monkeypatch):
        release, looked = threading.Event(), threading.Event()

        def get(_):
            looked.set()
            release.wait(5)

        monkeypatch.setattr(rules_engine, "redis_client", SimpleNamespace(get=get))
        monkeypatch.setattr(rules_engine, "_checked_at", float("-inf"))
        monkeypatch.setattr(rules_engine, "_reloading", threading.Lock())
        started = time.monotonic()
        assert rules_engine.current_rules().version == 0
        assert time.monotonic() - started < 1 and looked.wait(2)
        release.set()

    def test_the_built_in_rules_apply_until_one_is_published(self, monkeypatch):
        self.store(monkeypatch, None)
        rules_engine.reload()
        assert rules_engine.current_rules() == PublishedRules(version=0, rules=BUILT_IN)
