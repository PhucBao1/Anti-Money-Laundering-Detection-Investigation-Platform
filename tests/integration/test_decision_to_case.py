"""The case an analyst opens, built from the event the scoring service really emits.

Earlier tests wrote the event by hand and included fields the scorer never sent.
"""
import json

import pytest

from libs.features.aml import GRAPH_FEATURE_COLUMNS
from libs.schemas.pydantic_models.case import Case
from services.model_serving.src.services import ensemble_service, feature_service
from services.model_serving.src.services import inference_service
from services.model_serving.src.services.redis_feature_service import FeatureStoreUnavailable
from tests.conftest import SAMPLE_TX, SCATTER_VELOCITY, requires_model

pytestmark = requires_model


def _case_from(serving_app, payload=None) -> tuple[dict, Case]:
    body = serving_app.decide(payload).json()
    event = json.loads(json.dumps(serving_app.events[-1]))     # as it crosses Kafka
    return body, Case.from_audit_event(event)


def test_the_case_carries_the_scores_the_api_returned(serving_app):
    """B1: the event had no scores, so every case showed 0.0."""
    serving_app.set_velocity(SCATTER_VELOCITY)
    body, case = _case_from(serving_app)

    assert case.model_risk == body["scores"]["model_risk"] > 0
    assert case.model_score == body["scores"]["model_score"]
    assert case.rule_score == body["scores"]["rule_score"] > 0
    assert case.risk_score == body["risk_score"]


def test_the_case_carries_the_transfer_itself(serving_app):
    """B2 and B9: the case knew when it was scored, not when or how much money moved."""
    _, case = _case_from(serving_app, {**SAMPLE_TX, "amount_paid": 9500.0, "pay_currency": "Euro",
                                       "amount_received": 10200.0})

    assert case.event_time.isoformat() == "2022-09-01T03:17:00+00:00"
    assert case.decided_at.year >= 2026
    assert (case.amount_paid, case.pay_currency) == (9500.0, "Euro")
    assert (case.amount_received, case.recv_currency) == (10200.0, "US Dollar")
    assert case.payment_format == "reinvestment"


def test_an_event_without_scores_is_refused(serving_app):
    serving_app.decide()
    event = dict(serving_app.events[-1])
    del event["scores"]
    with pytest.raises(ValueError, match="scores"):
        Case.from_audit_event(event)


def test_an_unreadable_store_is_recorded_on_the_case(serving_app, monkeypatch):
    """B13."""
    def down(_node):
        raise FeatureStoreUnavailable("down")

    monkeypatch.setattr(feature_service, "get_velocity_features", down)
    body, case = _case_from(serving_app)

    assert {"sender_velocity", "receiver_velocity"} <= set(case.missing_features)
    assert body["missing_features"] == case.missing_features


def test_a_graph_model_is_explained_too(serving_app, monkeypatch):
    """B3: the explainer was handed 27 columns whatever the model was fitted on."""
    import lightgbm as lgb
    import numpy as np

    rng = np.random.default_rng(0)
    x = rng.normal(size=(400, len(GRAPH_FEATURE_COLUMNS)))
    sender_graph = GRAPH_FEATURE_COLUMNS.index("h_src_0")
    model = lgb.LGBMClassifier(n_estimators=10, verbose=-1)
    model.fit(x, x[:, sender_graph] > 0)

    bundle = ensemble_service.get_bundle()
    monkeypatch.setitem(bundle, "model", model)
    monkeypatch.setitem(bundle, "feature_columns", list(GRAPH_FEATURE_COLUMNS))
    monkeypatch.setattr(ensemble_service, "get_embeddings", lambda *n: (np.ones(32), np.ones(32)))
    inference_service._explainer = None

    top = serving_app.decide().json()["top_features"]

    assert top[0]["feature"] == "sender_graph_position"
    assert not any(f["feature"].startswith("h_") for f in top)


def test_a_failed_explanation_is_counted(serving_app, monkeypatch):
    from services.model_serving.src.core.metrics import EXPLANATION_FAILURES

    before = EXPLANATION_FAILURES._value.get()
    monkeypatch.setattr(inference_service, "_get_explainer", lambda: 1 / 0)
    assert serving_app.decide().json()["top_features"] == []
    assert EXPLANATION_FAILURES._value.get() == before + 1
