import json
import logging
import os
import signal
import time

import redis
from confluent_kafka import Consumer, KafkaError, TopicPartition

from services.feature_materializer.src.redis_sink import RedisFeatureSink

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

KAFKA_BROKERS = os.environ.get("KAFKA_BROKERS", "broker:29092")

# Sender-side velocity and receiver-side fan-in. Both are keyed by the graph node
# "<bank>_<account>" and carry disjoint field names, so they merge into one Redis
# hash per account.
FEATURE_TOPICS = ["fraud.velocity.features", "fraud.fanin.features"]

# Flink's running per-account totals, written by an upsert-kafka sink: the account is
# the Kafka key, and a null value is a tombstone. Lands in a different Redis key with
# no TTL — these are model features, not a five-minute window.
ACCOUNT_STATE_TOPIC = "fraud.account.state"

ALL_TOPICS = FEATURE_TOPICS + [ACCOUNT_STATE_TOPIC]

RETRY_DELAY_S = 2.0

consumer_config = {
    "bootstrap.servers": KAFKA_BROKERS,
    "group.id": "realtime-feature-consumer",
    "auto.offset.reset": "earliest",
    # Committed only after the Redis write. A replay overwrites the same key, so it is safe.
    "enable.auto.commit": False,
}

if os.environ.get("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT") == "SASL_SSL":
    consumer_config.update({
        "security.protocol": "SASL_SSL",
        "sasl.mechanism": "PLAIN",
        "sasl.username": "$ConnectionString",
        "sasl.password": os.environ["KAFKA_SASL_PASSWORD"],
    })

_running = True


def _shutdown(signum, frame):
    global _running
    logger.info("Shutdown signal received, stopping consumer...")
    _running = False


def materialize(msg, sink: RedisFeatureSink) -> None:
    """Write one message to Redis. Raises on a malformed message or a Redis failure."""
    if msg.topic() == ACCOUNT_STATE_TOPIC:
        # upsert-kafka puts the account in the KEY; a null value retracts it.
        account_id = msg.key().decode("utf-8")
        if msg.value() is None:
            sink.delete_account_state(account_id)
        else:
            sink.write_account_state(account_id, json.loads(msg.value()))
    else:
        data = json.loads(msg.value())
        sink.write_features(account_id=data["account"], features=data)


def process(consumer, msg, sink: RedisFeatureSink, sleep=time.sleep) -> bool:
    """Handle one message and commit it, or rewind to it. Return True if Redis was updated.

    On a Redis failure the message is read again before anything after it: committing a later
    offset would otherwise skip it for good, and account state has no other writer.
    """
    try:
        materialize(msg, sink)
        written = True
    except redis.RedisError:
        logger.exception("redis write failed at offset %s; retrying", msg.offset())
        consumer.seek(TopicPartition(msg.topic(), msg.partition(), msg.offset()))
        sleep(RETRY_DELAY_S)
        return False
    except Exception:
        # Malformed. Retrying cannot help, and it must not block the partition.
        logger.exception("skipping unusable message %s/%s/%s",
                         msg.topic(), msg.partition(), msg.offset())
        written = False
    consumer.commit(msg, asynchronous=False)
    return written


def main():
    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    consumer = Consumer(consumer_config)
    consumer.subscribe(ALL_TOPICS)

    redis_store = RedisFeatureSink()

    logger.info("feature materializer started")
    logger.info("consuming %s", ", ".join(ALL_TOPICS))

    try:
        while _running:
            msg = consumer.poll(1.0)

            if msg is None:
                continue

            if msg.error():
                if msg.error().code() == KafkaError._PARTITION_EOF:
                    continue
                logger.error("kafka error: %s", msg.error())
                continue

            process(consumer, msg, redis_store)
    finally:
        consumer.close()
        logger.info("Consumer closed cleanly")


if __name__ == "__main__":
    main()
