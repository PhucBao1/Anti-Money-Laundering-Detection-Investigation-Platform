"""
Chaos: Kafka is down, so the audit event cannot be published.

The decision must still reach the caller. Blocking a payment on the availability of
the audit log would turn a logging outage into a payments outage — but the loss is
real and must be visible, not swallowed into nothing.
"""

from services.model_serving.src.services import inference_service
from tests.conftest import requires_model

pytestmark = requires_model


def test_decision_survives_a_kafka_outage(serving_app, monkeypatch):
    def explode(_event, **_kw):
        raise ConnectionError("Kafka broker unreachable")

    monkeypatch.setattr(inference_service, "send_fraud_alert", explode)

    response = serving_app.decide()
    assert response.status_code == 200
    assert response.json()["decision"] in ("APPROVE", "REVIEW", "BLOCK")


def test_the_score_is_unchanged_by_the_outage(serving_app, monkeypatch):
    healthy = serving_app.decide().json()["risk_score"]

    monkeypatch.setattr(inference_service, "send_fraud_alert",
                        lambda _e, **_k: (_ for _ in ()).throw(ConnectionError("down")))
    degraded = serving_app.decide().json()["risk_score"]

    assert degraded == healthy


def test_a_lost_audit_event_is_counted(serving_app, monkeypatch):
    """
    The decision ships, but the compliance record has a hole in it. Swallowing that
    silently is how an audit gap survives to the next regulator visit.
    """
    from services.model_serving.src.core.metrics import AUDIT_PUBLISH_FAILURES

    before = AUDIT_PUBLISH_FAILURES._value.get()
    monkeypatch.setattr(inference_service, "send_fraud_alert",
                        lambda _e, **_k: (_ for _ in ()).throw(ConnectionError("down")))

    serving_app.decide()
    assert AUDIT_PUBLISH_FAILURES._value.get() == before + 1
