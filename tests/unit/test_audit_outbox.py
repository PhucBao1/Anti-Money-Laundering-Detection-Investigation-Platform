"""An audit event survives a broker outage and a killed process."""
from unittest.mock import MagicMock

import pytest

from services.model_serving.src.services import kafka_alert_service as service
from services.model_serving.src.services.audit_outbox import AuditOutbox


@pytest.fixture
def box(tmp_path, monkeypatch):
    outbox = AuditOutbox(str(tmp_path / "outbox.db"))
    monkeypatch.setattr(service, "_outbox", outbox)
    return outbox


@pytest.fixture
def broker(monkeypatch):
    fake = MagicMock()
    monkeypatch.setattr(service, "producer", fake)
    return fake


def _acknowledge(**kw):
    kw["on_delivery"](None, MagicMock())


def test_an_acknowledged_event_leaves_the_outbox(box, broker):
    broker.produce.side_effect = lambda *a, **kw: _acknowledge(**kw)
    service.send_fraud_alert({"transaction_id": "t1"})
    assert box.pending() == 0


def test_an_undelivered_event_is_resent(box, broker):
    broker.produce.side_effect = lambda *a, **kw: kw["on_delivery"]("broker down", None)
    service.send_fraud_alert({"transaction_id": "t1"})
    assert box.pending() == 1

    broker.produce.side_effect = lambda *a, **kw: _acknowledge(**kw)
    assert service.resend_unacknowledged(older_than=0) == 1
    assert box.pending() == 0


def test_an_event_outlives_the_process_that_scored_it(tmp_path):
    path = str(tmp_path / "outbox.db")
    AuditOutbox(path).add({"transaction_id": "t1"})           # killed before any ack
    assert AuditOutbox(path).claim_unacknowledged(0)[0][1] == {"transaction_id": "t1"}


def test_two_workers_do_not_claim_the_same_event(tmp_path):
    path = str(tmp_path / "outbox.db")
    first, second = AuditOutbox(path), AuditOutbox(path)
    first.add({"transaction_id": "t1"})
    assert len(first.claim_unacknowledged(0)) == 1
    assert second.claim_unacknowledged(30) == []


def test_a_full_producer_queue_does_not_lose_or_raise(box, broker):
    broker.produce.side_effect = BufferError("queue full")
    service.send_fraud_alert({"transaction_id": "t1"})
    assert box.pending() == 1


def test_losing_both_the_outbox_and_kafka_is_an_error(monkeypatch, broker):
    monkeypatch.setattr(service, "outbox", lambda: 1 / 0)
    broker.produce.side_effect = BufferError("queue full")
    with pytest.raises(BufferError):
        service.send_fraud_alert({"transaction_id": "t1"})
