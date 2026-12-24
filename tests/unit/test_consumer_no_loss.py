"""B12: no audit event is skipped, whatever fails while a case is being opened."""
import json
from unittest.mock import MagicMock

import psycopg2
import pytest

from case_manager import consumer
from tests.factories import decision_event


class Message:
    def __init__(self, offset, value):
        self._offset, self._value = offset, value

    topic = lambda self: "fraud.decisions.audit"          # noqa: E731
    partition = lambda self: 0                            # noqa: E731
    key = lambda self: None                               # noqa: E731
    offset = lambda self: self._offset                    # noqa: E731
    value = lambda self: self._value                      # noqa: E731


class Log:
    """One partition with Kafka's semantics: poll moves on by itself, seek moves back."""

    def __init__(self, values):
        self.messages = [Message(i, v) for i, v in enumerate(values)]
        self.position = self.committed = 0

    def poll(self):
        message = self.messages[self.position]
        self.position += 1
        return message

    def seek(self, partition):
        self.position = partition.offset

    def commit(self, message):
        self.committed = message.offset() + 1


@pytest.fixture
def stored(monkeypatch):
    cases = []
    monkeypatch.setattr(consumer, "enrich_with_ring", lambda event: None)
    monkeypatch.setattr(consumer.store, "add_alert", lambda alert: cases.append(alert) or "case_1")
    return cases


def _event(name):
    return json.dumps(decision_event(transaction_id=name)).encode()


def _run(log, producer=None):
    producer = producer or MagicMock(**{"flush.return_value": 0})
    processor = consumer.EventProcessor(log, producer, sleep=lambda s: None)
    for _ in range(100):
        if log.position == len(log.messages):
            return processor, producer
        processor.process(log.poll())
    raise AssertionError("the consumer never got past an event")


def test_a_database_outage_delays_an_event_but_does_not_skip_it(monkeypatch, stored):
    outage = iter([True] * 12)        # longer than MAX_ATTEMPTS

    def add_alert(case):
        if case.transaction_id == "first" and next(outage, False):
            raise psycopg2.OperationalError("connection refused")
        stored.append(case)
        return "case_1"

    monkeypatch.setattr(consumer.store, "add_alert", add_alert)
    log = Log([_event("first"), _event("second")])
    _, producer = _run(log)

    assert [c.transaction_id for c in stored] == ["first", "second"]
    assert log.committed == 2
    producer.produce.assert_not_called()


@pytest.mark.parametrize("payload", [
    b"not json",
    json.dumps({k: v for k, v in decision_event().items() if k != "scores"}).encode(),
])
def test_an_unusable_event_is_dead_lettered_at_once(stored, payload):
    log = Log([payload, _event("good")])
    processor, producer = _run(log)

    assert processor.dead == 1
    assert producer.produce.call_args.kwargs["value"] == payload
    assert "source" in producer.produce.call_args.kwargs["headers"]
    assert [c.transaction_id for c in stored] == ["good"]


def test_an_event_that_keeps_failing_is_dead_lettered(monkeypatch, stored):
    attempts = []

    def add_alert(case):
        if case.transaction_id == "poison":
            attempts.append(1)
            raise RuntimeError("a bug")
        stored.append(case)
        return "case_1"

    monkeypatch.setattr(consumer.store, "add_alert", add_alert)
    processor, _ = _run(Log([_event("poison"), _event("good")]))

    assert len(attempts) == consumer.MAX_ATTEMPTS
    assert processor.dead == 1
    assert [c.transaction_id for c in stored] == ["good"]


def test_nothing_is_committed_while_the_dead_letter_topic_is_down(stored):
    log = Log([b"not json"])
    producer = MagicMock(**{"flush.return_value": 1})
    processor = consumer.EventProcessor(log, producer, sleep=lambda s: None)
    for _ in range(10):
        processor.process(log.poll())
    assert log.committed == 0
    assert log.position == 0
