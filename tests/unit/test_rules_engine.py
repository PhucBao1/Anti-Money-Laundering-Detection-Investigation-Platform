"""
Rules encode AML typologies, so they are tested by typology, not by threshold arithmetic.

And they are now tested for their EVIDENCE, not only their score. `evaluate_rules` used to
return a bare float: the caller learned `rule_score = 1.0` and nothing else — not which
rule fired, not what value tripped it. That threw away the entire reason rules exist
alongside the model:

  * an analyst cannot act on "1.0"; they can act on "paid 47 distinct counterparties
    across 30 banks in the last hour";
  * a regulator asking why a payment was stopped is owed the rule, the threshold, and the
    observed value;
  * an LLM asked to draft the case narrative from a float has no choice but to invent the
    reasoning — the worst possible failure mode in a compliance record.
"""
from datetime import datetime

from libs.schemas.pydantic_models.transaction import TransactionRequest
from services.model_serving.src.services.rules_engine import RuleHit, evaluate_rules

NO_VELOCITY = {}
BENIGN_FEATURES = {"src_outdeg": 40, "self_loop": 0, "same_currency": 1}


def txn(**overrides):
    base = dict(
        event_time=datetime(2022, 9, 1, 3, 0),
        from_bank="020", from_account="AAA", to_bank="03196", to_account="BBB",
        amount_paid=500.0, pay_currency="US Dollar",
        amount_received=500.0, recv_currency="US Dollar",
        payment_format="ACH",
    )
    return TransactionRequest(**{**base, **overrides})


def score(transaction, features, velocity) -> float:
    """Just the number, for the typology tests below."""
    return evaluate_rules(transaction, features, velocity)[0]


def typologies(transaction, features, velocity) -> set:
    return {hit.typology for hit in evaluate_rules(transaction, features, velocity)[1]}


# ---------------------------------------------------------------------------
# The typologies. Behaviour unchanged: the score is still the sum, capped at 1.
# ---------------------------------------------------------------------------

def test_a_quiet_transaction_scores_zero():
    assert score(txn(), BENIGN_FEATURES, NO_VELOCITY) == 0.0


def test_scatter_fires_on_many_distinct_receivers():
    high = score(txn(), BENIGN_FEATURES, {"distinct_receivers_1h": 12})
    fewer = score(txn(), BENIGN_FEATURES, {"distinct_receivers_1h": 6})
    assert high > fewer > 0, "more receivers is never less suspicious than fewer"
    assert "SCATTER" in typologies(txn(), BENIGN_FEATURES, {"distinct_receivers_1h": 12})


def test_gather_fires_on_many_distinct_senders():
    # The mule pattern: a sender-side rule cannot see it.
    assert score(txn(), BENIGN_FEATURES, {"distinct_senders_1h": 15}) > 0
    assert "GATHER" in typologies(txn(), BENIGN_FEATURES, {"distinct_senders_1h": 15})


def test_layering_needs_both_cross_bank_ratio_and_volume():
    # A single cross-bank payment is ordinary; a sustained stream of them is not.
    one_off = score(txn(), BENIGN_FEATURES,
                    {"cross_bank_ratio_1h": 1.0, "tx_count_1h": 1})
    sustained = score(txn(), BENIGN_FEATURES,
                      {"cross_bank_ratio_1h": 1.0, "tx_count_1h": 10})
    assert one_off == 0.0
    assert sustained > 0


def test_large_payment_from_an_account_with_no_history():
    fresh = score(txn(amount_paid=500_000.0, amount_received=500_000.0),
                  {**BENIGN_FEATURES, "src_outdeg": 0}, NO_VELOCITY)
    established = score(txn(amount_paid=500_000.0, amount_received=500_000.0),
                        BENIGN_FEATURES, NO_VELOCITY)
    assert fresh > established


def test_currency_conversion_on_a_self_transfer():
    # Moving value between currencies without changing owner is a layering step.
    features = {**BENIGN_FEATURES, "self_loop": 1, "same_currency": 0}
    assert score(txn(), features, NO_VELOCITY) > 0
    assert "LAYERING" in typologies(txn(), features, NO_VELOCITY)


def test_score_is_capped_at_one():
    everything = {"distinct_receivers_1h": 99, "distinct_senders_1h": 99,
                  "cross_bank_ratio_1h": 1.0, "tx_count_1h": 99,
                  "total_amount_1h": 9e9}
    features = {"src_outdeg": 0, "self_loop": 1, "same_currency": 0}
    assert score(txn(amount_paid=9e6, amount_received=9e6), features, everything) == 1.0


def test_no_rule_reads_the_label():
    # `historical_fraud_rate` was an aggregate of is_laundering over the account's own
    # transactions — target leakage dressed up as a rule. Inspect the function body, not
    # the module: the module docstring names what was removed.
    import ast
    import inspect
    from services.model_serving.src.services import rules_engine

    tree = ast.parse(inspect.getsource(rules_engine.evaluate_rules))
    literals = {n.value for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not {s for s in literals if "fraud_rate" in s or "laundering" in s}


# ---------------------------------------------------------------------------
# The evidence. This is what the rules are FOR.
# ---------------------------------------------------------------------------

def test_a_quiet_transaction_produces_no_hits():
    assert evaluate_rules(txn(), BENIGN_FEATURES, NO_VELOCITY)[1] == []


def test_every_hit_carries_the_value_that_fired_it_and_the_threshold():
    """
    "1.0" is not a reason. An investigator, a regulator and an LLM all need the same three
    things: which rule, what it looked at, and what it expected.
    """
    _, hits = evaluate_rules(txn(), BENIGN_FEATURES, {"distinct_receivers_1h": 47})

    hit = next(h for h in hits if h.typology == "SCATTER")
    assert hit.evidence["distinct_receivers_1h"] == 47
    assert hit.evidence["threshold"] == 10
    assert "47" in hit.description, "the description has to be readable by a human"


def test_the_score_is_exactly_the_sum_of_its_hits():
    """A score that does not decompose into its reasons is not an explanation."""
    total, hits = evaluate_rules(
        txn(), BENIGN_FEATURES,
        {"distinct_receivers_1h": 12, "distinct_senders_1h": 15, "tx_count_1h": 25})

    assert hits, "this should have fired several rules"
    assert total == min(sum(h.weight for h in hits), 1.0)


def test_a_gather_scatter_mule_names_both_halves():
    """
    The whole typology: money in from many, out to many. A sender-side rule alone sees
    half of it — which is why the receiver's fan-in is a separate rule with its own hit.
    """
    _, hits = evaluate_rules(txn(), BENIGN_FEATURES, {
        "distinct_receivers_1h": 47, "distinct_senders_1h": 52,
        "cross_bank_ratio_1h": 1.0, "tx_count_1h": 90, "total_amount_1h": 8_000_000.0})

    kinds = {h.typology for h in hits}
    assert {"SCATTER", "GATHER", "LAYERING", "BURST"} <= kinds, kinds


def test_a_hit_serialises_for_the_case_file_and_the_audit_topic():
    _, hits = evaluate_rules(txn(), BENIGN_FEATURES, {"distinct_senders_1h": 15})
    record = hits[0].as_dict()

    assert set(record) == {"rule_id", "typology", "weight", "description", "evidence"}
    assert isinstance(record["evidence"], dict)
    # Frozen: a case file that can be rewritten after the fact is not a case file.
    assert isinstance(hits[0], RuleHit)
