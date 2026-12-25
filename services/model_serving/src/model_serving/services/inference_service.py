"""
The decision path: features -> score -> BLOCK / REVIEW / APPROVE, plus an audit event.

"""
import logging
import time
from datetime import datetime, timezone

import pandas as pd
import shap
from opentelemetry import trace

from fincrime_core.contracts.decision import DecisionEvent, DecisionScores
from fincrime_core.rules import BUILT_IN
from model_serving.core.config import settings
from model_serving.core.metrics import (
    AUDIT_PUBLISH_FAILURES,
    EXPLANATION_FAILURES,
    MISSING_FEATURES,
)
from model_serving.services.ensemble_service import compute_final_risk, get_bundle
from model_serving.services.feature_service import get_online_features
from model_serving.services.kafka_alert_service import send_fraud_alert

logger = logging.getLogger(__name__)

_explainer = None

_GRAPH_FEATURE_NAMES = {"h_src_": "sender_graph_position", "h_dst_": "receiver_graph_position"}


def _get_explainer():
    global _explainer
    if _explainer is None:
        _explainer = shap.TreeExplainer(get_bundle()["model"])
    return _explainer


def warm_up() -> None:
    """Build the explainer, so the first payment does not wait for it."""
    try:
        _get_explainer()
    except Exception:
        # Decisions go out without an explanation; see `decide`.
        logger.exception("no explainer")


def _explain_top_features(vector: list[float], n: int = 5) -> list[dict]:
    """Return the n largest SHAP contributions to this score.

    The columns are the bundle's own: 27 without the graph, 91 with it. The 64 embedding
    columns mean nothing one by one, so each account's 32 are summed into a single entry.
    """
    columns = list(get_bundle()["feature_columns"])
    values = _get_explainer().shap_values(pd.DataFrame([vector], columns=columns))
    # Older SHAP returns a list of two arrays for a binary classifier.
    if isinstance(values, list):
        values = values[1]

    totals: dict[str, float] = {}
    for column, value in zip(columns, values[0]):
        name = _GRAPH_FEATURE_NAMES.get(column[:6], column)
        totals[name] = totals.get(name, 0.0) + float(value)
    ranked = sorted(totals.items(), key=lambda p: abs(p[1]), reverse=True)
    return [{"feature": f, "contribution": round(v, 4)} for f, v in ranked[:n]]


def block_threshold() -> float:
    """
    The block line, on the RISK scale — a percentile of historical risk, in [0,1].

    Fitted on validation and shipped inside the bundle, so it belongs to the model it was
    fitted for and a retrain moves it without anyone editing config.

    WHY A PERCENTILE AND NOT A MARGIN. The threshold lived on the margin for exactly as long
    as there was one model. An ensemble has two, and their margins are not commensurable —
    LightGBM's reach 338, the head's are single digits. Adding them, or thresholding a blend
    of them, hands the decision to whichever model happens to be more spread out. Percentiles
    are the same units for both, which is the only reason a GBM-only bundle and an ensemble
    bundle can share one threshold and one line of code below.

    And it is what an operations team actually negotiates. "Block the top 0.13% of traffic" is
    a sentence a compliance officer can hold you to. "Block above a margin of 122.683" is not.

    WHAT IT REPLACED. The threshold before this lived on the CALIBRATED probability, and that
    scale ran out from under it: isotonic left 81 distinct values, the F1 search picked the
    largest, and the largest was the calibrator's ceiling — reachable only where the sigmoid
    saturates to exactly 1.0. It still blocked, so nothing looked broken. But the boundary had
    no resolution left and the block rate could not be tuned at all.
    """
    bundle = get_bundle()
    gnn = bundle.get("gnn")

    if gnn is not None and "ensemble_threshold" in gnn:
        # Fitted on the BLENDED val scores. A threshold picked on one model and applied to a
        # blend of two compares different quantities — the same class of mistake that made
        # BLOCK unreachable on this platform once already.
        return float(gnn["ensemble_threshold"])

    # No blend, or a blend the gate REFUSED (ml/gates/blend_gate.py). In either case the decision
    # score is the GBM's own percentile, so the threshold is its margin mapped through its own
    # reference distribution. Monotone, so this decides identically to thresholding the margin
    # directly — it just says it in the units everything else now speaks.
    #
    # The ensemble threshold is DROPPED rather than reused when the gate rejects a blend, and
    # that is not tidiness: it was fitted on a blended score that is no longer computed, and
    # applying it to a different quantity is exactly how BLOCK became unreachable here before.
    return float(bundle["margin_ranker"].predict_one(bundle["margin_threshold"]))


def classify(model_risk: float, rule_score: float,
             rules_alert_at: float = BUILT_IN.alert_at) -> str:
    """
    Model decides; rules escalate.

    BLOCK is the model's call, against its own fitted line — at a 0.1% base rate no absolute
    constant can play that role (see core/config.py).

    REVIEW is either the model being suspicious-but-not-sure, or the rules shouting. The rules
    ceiling is REVIEW by construction: a heuristic may put a transaction in front of an
    analyst, but it may never freeze a customer's money on its own.

    THE REVIEW BAND IS A SLICE OF TRAFFIC, and that is the point of doing this on percentiles.
    `REVIEW_BAND = 0.005` means "and the next 0.5% of traffic after the block line" — a number
    an analyst team can size their day against. The two dials it replaced could not be reasoned
    about at all: a FRACTION of a probability, and then a FIXED NUMBER OF LOGITS, neither of
    which tells anyone how many alerts land in the queue tomorrow morning.
    """
    block_at = block_threshold()
    if model_risk >= block_at:
        return "BLOCK"
    if model_risk >= block_at - settings.REVIEW_BAND:
        return "REVIEW"
    if rule_score >= rules_alert_at:
        return "REVIEW"
    return "APPROVE"


def decide(transaction) -> dict:
    """
    Score one transaction.

    Both endpoints' histories are fetched: the sender's says whether this account
    habitually moves money, the receiver's whether it is collecting from many
    sources. A mule is invisible from the sender's side alone.
    """
    span = trace.get_current_span()

    _t0 = time.perf_counter()
    features = get_online_features(transaction.sender_node, transaction.receiver_node)
    span.set_attribute("aml.feature_retrieval_ms", (time.perf_counter() - _t0) * 1000)

    scores = compute_final_risk(transaction, features)
    final_score = scores["final_score"]

    decision = classify(scores["model_risk"], scores["rule_score"], scores["rules_alert_at"])

    span.set_attribute("aml.decision", decision)
    span.set_attribute("aml.risk_score", final_score)
    span.set_attribute("aml.model_risk", scores["model_risk"])   # THE blend actually decided on
    span.set_attribute("aml.rule_score", scores["rule_score"])
    # Both models, not just the blend — this is the "ensemble must earn its weight" story with
    # live numbers: gbm_risk and gnn_risk on the SAME [0,1] scale, so a dashboard can show whether
    # the graph agrees with the tree, disagrees, or (blend_weight_gbm=1.0, the locally-measured
    # bundle) never gets a vote at all. OpenTelemetry attributes reject None, so gnn_risk is only
    # set when a graph model is actually in the bundle.
    span.set_attribute("aml.gbm_risk", scores["gbm_risk"])
    if scores["gnn_risk"] is not None:
        span.set_attribute("aml.gnn_risk", scores["gnn_risk"])
    # The whole story of whether the graph feature means anything on THIS request. True on every
    # request is the platform's own metric telling you the nightly materialisation job never ran
    # (or the parquet was never uploaded) — see gnn-materialize in the Azure Terraform.
    span.set_attribute("aml.gnn_cold_start", scores["gnn_cold_start"])

    _t0 = time.perf_counter()
    try:
        top_features = _explain_top_features(scores["model_vector"])
    except Exception:
        # The explanation is for a human reviewer; losing it must not lose the decision.
        EXPLANATION_FAILURES.inc()
        logger.exception("no explanation for %s", transaction.transaction_id)
        top_features = []
    span.set_attribute("aml.shap_explain_ms", (time.perf_counter() - _t0) * 1000)

    for name in scores["missing_features"]:
        MISSING_FEATURES.labels(name).inc()

    # Audit every decision, approvals included: one that turns out to be laundering has to be
    # replayable. A failure here is counted, not raised, so it cannot stop payments.
    rule_hits = [hit.as_dict() for hit in scores["rule_hits"]]

    public_scores = {
        "model_risk": scores["model_risk"],     # what the decision was taken on, a percentile
        "model_score": scores["model_score"],   # calibrated probability, for a human
        "gbm_margin": scores["model_margin"],
        "gbm_risk": scores["gbm_risk"],
        "gnn_margin": scores["gnn_margin"],     # None when no graph model is deployed
        "gnn_risk": scores["gnn_risk"],
        "rule_score": scores["rule_score"],
    }

    _t0 = time.perf_counter()
    try:
        event = DecisionEvent(
            transaction_id=transaction.transaction_id,
            decision=decision,
            sender_node=transaction.sender_node,
            receiver_node=transaction.receiver_node,
            event_time=transaction.event_time,
            timestamp=datetime.now(timezone.utc),
            amount_paid=transaction.amount_paid,
            pay_currency=transaction.pay_currency,
            amount_received=transaction.amount_received,
            recv_currency=transaction.recv_currency,
            payment_format=transaction.payment_format,
            risk_score=final_score,
            scores=DecisionScores(**public_scores),
            rule_hits=rule_hits,
            rules_version=scores["rules_version"],
            top_features=top_features,
            feature_snapshot=scores["model_features"],
            missing_features=scores["missing_features"],
        )
        send_fraud_alert(event.model_dump(mode="json"))
    except Exception:
        AUDIT_PUBLISH_FAILURES.inc()
        logger.error("audit event lost for %s", transaction.transaction_id, exc_info=True)
    span.set_attribute("aml.audit_publish_ms", (time.perf_counter() - _t0) * 1000)

    return {
        "decision": decision,
        "risk_score": final_score,
        "top_features": top_features,
        # Which typologies fired, and the observed value that fired each. `rule_score = 1.0`
        # tells an analyst nothing they can act on; "paid 47 distinct counterparties across
        # 30 banks in the last hour" is a case.
        "rule_hits": rule_hits,
        "rules_version": scores["rules_version"],
        "scores": public_scores,
        "missing_features": scores["missing_features"],
        "features": {**scores["model_features"], **scores["velocity_features"]},
    }
