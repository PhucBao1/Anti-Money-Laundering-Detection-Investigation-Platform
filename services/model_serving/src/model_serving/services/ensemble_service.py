"""
Risk score for one transaction: LightGBM and GraphSAGE, blended with streaming rules.

The blend that remains is deliberate: the models carry the decision, and the rules contribute
at most RULE_WEIGHT, so a rules-only signal cannot by itself push a transaction past the block
threshold.

THE GRAPH MODEL RUNS HERE, AND IT DOES NOT TOUCH THE GRAPH.
-----------------------------------------------------------
GraphSAGE cannot be served the way it is trained: scoring one payment would message-pass over
2.07M accounts and 22M transfers. But the model factorises along the seam that matters — the
convolutions depend only on the graph, the head depends only on two node vectors and the edge.

So the convolutions run nightly in batch, their output (one 32-vector per account) lands in
Redis beside the velocity features, and this module fetches two vectors and runs a 10k-parameter
MLP. See fincrime_core.scoring.gnn_head.
"""
import math
import threading
import time

from opentelemetry import trace

from fincrime_core.features.aml import build_features, feature_vector
from model_serving.core.config import settings
from model_serving.services.model_registry import load_bundle
from model_serving.services.redis_feature_service import (
    FeatureStoreUnavailable,
    get_embeddings,
)
from model_serving.services.rules_engine import current_rules, evaluate_rules

# `final_score` blends the two for RANKING — an analyst queue sorted by it puts the
# cases with both a suspicious model and loud rules on top. It is no longer what the
# decision is taken on: adding a probability squashed toward a 0.1% base rate to an
# uncalibrated 0..1 rule score, then comparing the sum to an absolute constant, mixes
# two different scales and made BLOCK unreachable. inference_service.classify() reads
# the two scores separately, against the model's own fitted threshold.
RULE_WEIGHT = 0.2

_bundle = None
_lock = threading.Lock()


def get_bundle() -> dict:
    """
    Lazy-load {model, threshold, encoders, scaler, feature_columns} once, thread-safely.

    Where it comes from — the MLflow registry's Production stage, or a local file — is
    settings.MODEL_SOURCE. Either way it is validated against this service's feature
    contract before it is served; see services/model_registry.py for why that check is
    the whole point.
    """
    global _bundle
    if _bundle is not None:
        return _bundle

    with _lock:
        if _bundle is None:
            _bundle = load_bundle(
                source=settings.MODEL_SOURCE,
                path=settings.AML_MODEL_PATH,
                name=settings.MODEL_NAME,
                stage=settings.MODEL_STAGE,
                tracking_uri=settings.MLFLOW_TRACKING_URI,
            )
    return _bundle


def model_features(transaction, feature_bundle: dict) -> dict:
    """The 15 model features, from the transaction plus both accounts' history."""
    return build_features(
        event_time=transaction.event_time,
        from_bank=transaction.from_bank,
        from_account=transaction.from_account,
        to_bank=transaction.to_bank,
        to_account=transaction.to_account,
        amount_paid=transaction.amount_paid,
        pay_currency=transaction.pay_currency,
        amount_received=transaction.amount_received,
        recv_currency=transaction.recv_currency,
        payment_format=transaction.payment_format,
        src_state=feature_bundle.get("src_state"),
        dst_state=feature_bundle.get("dst_state"),
        encoders=get_bundle()["encoders"],
        velocity=feature_bundle.get("velocity"),
    )


def compute_final_risk(transaction, feature_bundle: dict) -> dict:
    features = model_features(transaction, feature_bundle)
    velocity = feature_bundle.get("velocity", {})

    bundle = get_bundle()

    # ONE inference, in the MARGIN space — the summed leaf values, before the sigmoid.
    #
    # `predict_proba` would give the sigmoid of exactly this number, and that sigmoid is
    # where the model's best signal goes to die. Trained with a class weight against a
    # 0.1% base rate, the sum routinely passes 37, and sigmoid(37) rounds to exactly 1.0
    # in float64. On 400,000 real gold rows, 1,097 came back at probability 1.0 — one
    # distinct probability across 931 distinct margins spanning a logit range of 36.7 to
    # 338.4. The top of the queue was 1,097 rows in arbitrary order.
    #
    # Ranking those same rows by margin instead of probability, at a 0.05% alert budget:
    # 47 laundering caught instead of 16, at 23.5% precision instead of 8.0%. Same trees,
    # same weights. The signal was always there; the sigmoid threw it away.
    # THE EMBEDDINGS ARE FETCHED ONCE, AND BOTH MODELS MAY WANT THEM.
    #
    # A 91-feature LightGBM takes the graph as 64 more columns; the GraphSAGE head takes it as
    # two 32-vectors. Same two Redis reads either way — the lookup is not duplicated, and a
    # bundle that wants neither pays for neither.
    columns = list(bundle["feature_columns"])
    wants_graph = any(c.startswith("h_") for c in columns) or bundle.get("gnn")

    missing = list(feature_bundle.get("missing", ()))
    h_src = h_dst = None
    if wants_graph:
        # A missing embedding is a COLD ACCOUNT, not an error. redis_feature_service counts
        # every miss — and that counter is the ONLY signal that the nightly materialisation
        # died, because the request still succeeds and the model just goes quiet.
        try:
            h_src, h_dst = get_embeddings(transaction.sender_node, transaction.receiver_node)
        except FeatureStoreUnavailable:
            missing.append("graph_embeddings")

    span = trace.get_current_span()
    _t0 = time.perf_counter()
    vector = feature_vector(features, columns, h_src, h_dst)
    margin = float(bundle["model"].predict([vector], raw_score=True)[0])
    span.set_attribute("aml.gbm_inference_ms", (time.perf_counter() - _t0) * 1000)

    # THREE NUMBERS, THREE JOBS. Conflating any two of them costs one of them.
    #
    #   margin       -> the DECISION. Unbounded, never saturates, never ties.
    #   model_risk   -> the RANKING. The margin's percentile against VAL, so it is bounded
    #                   in [0,1] and can be blended with the rule score — and it is the
    #                   sentence an analyst wants: "top 0.03% of anything we have seen".
    #   model_score  -> the NUMBER SHOWN. A calibrated probability, because "0.0136" has to
    #                   mean 1.36% to an analyst and to an auditor. It is a step function
    #                   and it DOES tie, which is precisely why it decides nothing.
    prob = 1.0 / (1.0 + math.exp(-margin)) if margin > -700 else 0.0   # == predict_proba
    model_score = bundle["calibrator"].predict_one(prob)
    gbm_risk = bundle["margin_ranker"].predict_one(margin)

    # ---- the graph model -------------------------------------------------------------
    #
    # `model_risk` is what gets DECIDED on, and it is a percentile of historical risk — the
    # same units whether one model produced it or two. That is the only reason a GBM-only
    # bundle and an ensemble bundle can share one threshold, one REVIEW band, and one line
    # in classify(). A blend expressed in logits could not: the two models' margins live on
    # unrelated scales (LightGBM's reach 338, the head's are single digits), and adding them
    # would simply hand the decision to whichever is more spread out.
    gnn = bundle.get("gnn")
    gnn_margin = None
    gnn_risk = None

    if gnn is not None:
        head = gnn["head"]
        _t0 = time.perf_counter()
        gnn_margin = head.margin(
            h_src if h_src is not None else head.zero_embedding,
            h_dst if h_dst is not None else head.zero_embedding,
            features)
        span.set_attribute("aml.gnn_inference_ms", (time.perf_counter() - _t0) * 1000)
        gnn_risk = gnn["margin_ranker"].predict_one(gnn_margin)

        w = float(gnn["blend_weight_gbm"])
        model_risk = w * gbm_risk + (1.0 - w) * gnn_risk
    else:
        model_risk = gbm_risk

    # The hits, not just the number. `rule_score = 1.0` tells an analyst nothing they can
    # act on; "paid 47 distinct counterparties across 30 banks in the last hour" is a case.
    # It is also what an auditor is owed when they ask why a payment was stopped.
    # One read, so the score, the review line and the recorded version belong together.
    published = current_rules()
    rule_score, rule_hits = evaluate_rules(transaction, features, velocity, published)
    ranking_score = (1 - RULE_WEIGHT) * model_risk + RULE_WEIGHT * rule_score

    return {
        "final_score": float(ranking_score),   # the queue's order
        "model_risk": model_risk,              # THE DECISION SCALE: a percentile in [0,1]
        "model_margin": margin,                # LightGBM's logit
        "gbm_risk": gbm_risk,                  # its percentile, before any blending
        "gnn_margin": gnn_margin,              # GraphSAGE's logit, or None if not deployed
        "gnn_risk": gnn_risk,
        "model_score": model_score,            # the probability a human reads
        "rule_score": rule_score,
        "rule_hits": rule_hits,
        "rules_version": published.version,
        "rules_alert_at": published.rules.alert_at,
        "model_features": features,
        # The exact input the trees saw, so the explanation is of this score and no other.
        "model_vector": vector,
        "missing_features": missing,
        "velocity_features": velocity,
        # True when the graph was WANTED but one or both embeddings came back None — a cold
        # account, or the nightly materialisation job died. False when the bundle has no graph
        # feature at all (wants_graph=False), which is not a miss, just not applicable.
        "gnn_cold_start": wants_graph and (h_src is None or h_dst is None),
    }
