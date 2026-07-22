import json
import logging
import os
import signal

from confluent_kafka import Consumer, KafkaError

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

consumer_config = {
    "bootstrap.servers": KAFKA_BROKERS,
    "group.id": "realtime-feature-consumer",
    "auto.offset.reset": "earliest",
    # Commit offsets only after a successful Redis write (see loop) so a crash
    # re-processes rather than silently drops — at-least-once into an
    # idempotent HSET (same key overwritten), which is safe for velocity.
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


def main():
    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    consumer = Consumer(consumer_config)
    consumer.subscribe(ALL_TOPICS)

    redis_store = RedisFeatureSink()

    logger.info("🚀 Realtime feature materializer started")
    logger.info(f"📚 Consuming {', '.join(ALL_TOPICS)} → Redis")

    try:
        while _running:
            msg = consumer.poll(1.0)

            if msg is None:
                continue

            if msg.error():
                if msg.error().code() == KafkaError._PARTITION_EOF:
                    continue
                logger.error(f"Kafka error: {msg.error()}")
                continue

            try:
                if msg.topic() == ACCOUNT_STATE_TOPIC:
                    # upsert-kafka: the account is the Kafka KEY, and a retraction
                    # arrives as a null value. Decoding msg.value() first would raise
                    # on the tombstone, and since we do not commit on error, the
                    # partition would stall on it forever.
                    account_id = msg.key().decode("utf-8")
                    if msg.value() is None:
                        redis_store.delete_account_state(account_id)
                    else:
                        redis_store.write_account_state(
                            account_id, json.loads(msg.value().decode("utf-8")))
                else:
                    data = json.loads(msg.value().decode("utf-8"))
                    account_id = data["account"]
                    redis_store.write_features(account_id=account_id, features=data)

                consumer.commit(msg, asynchronous=False)
                logger.info(f"✅ Materialized {msg.topic()} for {account_id} → Redis")

            except Exception as e:
                # Do NOT commit — message will be re-delivered on restart.
                logger.error(f"Error processing message: {e}", exc_info=True)
                continue
    finally:
        consumer.close()
        logger.info("Consumer closed cleanly")


if __name__ == "__main__":
    main()
