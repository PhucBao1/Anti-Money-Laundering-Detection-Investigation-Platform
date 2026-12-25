"""A Redis outage must not make the materializer skip an account's state."""
import json
from unittest.mock import MagicMock

import redis

from services.feature_materializer.src import main


def _message(value):
    return MagicMock(**{"topic.return_value": main.ACCOUNT_STATE_TOPIC,
                        "partition.return_value": 1, "offset.return_value": 42,
                        "key.return_value": b"020_A", "value.return_value": value})


def test_a_redis_outage_rewinds_and_does_not_commit():
    consumer, sink = MagicMock(), MagicMock()
    sink.write_account_state.side_effect = redis.ConnectionError("down")

    assert main.process(consumer, _message(b"{}"), sink, sleep=lambda s: None) is False

    consumer.commit.assert_not_called()
    rewound = consumer.seek.call_args.args[0]
    assert (rewound.partition, rewound.offset) == (1, 42)


def test_a_malformed_message_does_not_block_the_partition():
    consumer = MagicMock()
    assert main.process(consumer, _message(b"not json"), MagicMock()) is False
    consumer.commit.assert_called_once()


def test_state_is_written_then_committed():
    consumer, sink = MagicMock(), MagicMock()
    state = {"out_degree": 4}
    assert main.process(consumer, _message(json.dumps(state).encode()), sink) is True
    sink.write_account_state.assert_called_once_with("020_A", state)
    consumer.commit.assert_called_once()


def test_a_tombstone_deletes_the_account():
    sink = MagicMock()
    main.process(MagicMock(), _message(None), sink)
    sink.delete_account_state.assert_called_once_with("020_A")
