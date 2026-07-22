"""
The scoring API end to end: real model, real features, faked stores.

The old version of this file mocked XGBoost and asserted the response contained a
`fraud_type` field. It could not have detected that the service no longer imported.
"""

from tests.conftest import SAMPLE_TX, SCATTER_VELOCITY, requires_model

pytestmark = requires_model


def test_health_is_liveness(serving_app):
    assert serving_app.client.get("/health").status_code == 200


def test_ready_reports_whether_the_model_is_loaded(serving_app):
    # The old /readiness returned "ready" unconditionally, so a pod accepted traffic
    # before its lazily-loaded model existed.
    assert serving_app.client.get("/ready").status_code == 200


def test_not_ready_without_a_model(serving_app, monkeypatch):
    from services.model_serving.src.core.config import settings
    from services.model_serving.src.services import ensemble_service
    monkeypatch.setattr(settings, "MODEL_SOURCE", "file")
    monkeypatch.setattr(settings, "AML_MODEL_PATH", "/nonexistent/aml_lgbm.pkl")
    monkeypatch.setattr(ensemble_service, "_bundle", None)

    # Liveness stays up (a restart would not conjure a model); readiness must not.
    assert serving_app.client.get("/health").status_code == 200
    assert serving_app.client.get("/ready").status_code == 503


def test_missing_api_key_is_rejected(serving_app):
    assert serving_app.decide(api_key=None).status_code == 403


def test_wrong_api_key_is_rejected(serving_app):
    assert serving_app.decide(api_key="nope").status_code == 403


def test_a_quiet_transaction_is_approved(serving_app):
    body = serving_app.decide().json()
    assert body["decision"] == "APPROVE"
    assert 0.0 <= body["risk_score"] <= 1.0


def test_a_confident_model_score_blocks(serving_app):
    # Far past any margin the real margin_ranker was fit on, so its percentile output is
    # pinned at the top of the hyperbolic tail regardless of this bundle's own distribution.
    serving_app.force_model_margin(100.0)
    assert serving_app.decide().json()["decision"] == "BLOCK"


def test_the_response_carries_an_explanation(serving_app):
    body = serving_app.decide().json()
    assert {"transaction_id", "decision", "risk_score", "top_features", "scores"} <= set(body)
    # THREE NUMBERS, THREE JOBS (ensemble_service.py): model_risk decides/ranks, model_score
    # is the displayed calibrated probability, rule_score is the rules engine's own signal —
    # plus the gbm/gnn margin and risk this bundle blends between (blend_weight_gbm=1.0 here,
    # so gnn_* is carried for visibility, not decided on). All seven, exactly.
    assert body["scores"].keys() == {
        "model_risk", "model_score", "gbm_margin", "gbm_risk", "gnn_margin", "gnn_risk",
        "rule_score"}
    # SHAP over the real LightGBM: every named feature must be one the model has.
    from libs.features.aml import FEATURE_COLUMNS
    assert all(f["feature"] in FEATURE_COLUMNS for f in body["top_features"])


def test_transaction_id_is_derived_when_absent(serving_app):
    # The AML source has no id column; the API derives one and echoes it back.
    payload = {k: v for k, v in SAMPLE_TX.items() if k != "transaction_id"}
    body = serving_app.decide(payload).json()
    assert body["transaction_id"]
    assert serving_app.decide(payload).json()["transaction_id"] == body["transaction_id"]


def test_every_decision_is_audited_not_only_blocks(serving_app):
    serving_app.decide()
    assert len(serving_app.events) == 1
    event = serving_app.events[0]
    assert event["decision"] == "APPROVE"
    assert event["event_type"] == "audit"
    # An approval that later turns out to be laundering must be replayable.
    assert event["feature_snapshot"]
    assert event["sender_node"] == "020_800104D70"


def test_velocity_moves_both_the_model_and_the_rules(serving_app):
    """
    This test used to assert the OPPOSITE — that a burst left the model score untouched
    — and it was right, because the platform computed velocity, served it from Redis,
    and then handed the model twelve zeros. The windowed features are model inputs now;
    a scatter must move both scores, or the model is not seeing what the rules see.
    """
    quiet = serving_app.decide().json()
    serving_app.set_velocity(SCATTER_VELOCITY)
    scatter = serving_app.decide().json()

    # model_risk, not model_score: model_score is the CALIBRATED probability, a step function
    # that ties by design (see ensemble_service.py's "THREE NUMBERS, THREE JOBS" and the
    # margin-not-probability history this platform learned it from) — asserting inequality on
    # the field that is documented to tie is asserting on the wrong number. model_risk is the
    # margin's percentile, and it is what the decision actually ran on.
    assert scatter["scores"]["model_risk"] != quiet["scores"]["model_risk"]
    assert scatter["scores"]["rule_score"] > quiet["scores"]["rule_score"]
    assert scatter["risk_score"] > quiet["risk_score"]


def test_contract_violations_are_rejected(serving_app):
    bad = {**SAMPLE_TX, "payment_format": "Carrier Pigeon"}
    assert serving_app.decide(bad).status_code == 422
