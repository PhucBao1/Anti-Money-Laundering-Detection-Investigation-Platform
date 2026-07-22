"""
DLQ Reprocessing DAG — manual trigger only.
Reads failed messages from data/dlq_transactions.jsonl,
validates them, republishes valid ones back to Kafka, archives processed.

Trigger: Airflow UI → Trigger DAG
or CLI:  airflow dags trigger reprocess_dlq
"""

import json
import os
from datetime import datetime, timedelta

from confluent_kafka import SerializingProducer
from confluent_kafka.serialization import StringSerializer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer

from airflow import DAG
from airflow.operators.python import PythonOperator

DLQ_PATH     = "data/dlq_transactions.jsonl"
ARCHIVE_PATH = "data/dlq_archived.jsonl"
KAFKA_TOPIC  = "transactions.raw"
KAFKA_BROKERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "broker:29092")
SCHEMA_REGISTRY_URL = os.getenv("SCHEMA_REGISTRY_URL", "http://schema-registry:8081")
AVRO_SCHEMA_PATH = "libs/schemas/avro/transaction_v2.avsc"

# Metadata added by dlq_service.write_to_dlq() — not part of the Avro
# contract, must be stripped before republishing to transactions.raw.
DLQ_META_KEYS = {"_dlq_topic", "_dlq_error", "_dlq_failed_at"}

default_args = {
    "owner": "bao_data_engineer",
    "depends_on_past": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=5),
}


def read_dlq(**ctx):
    """Read DLQ file and push messages to XCom."""
    if not os.path.exists(DLQ_PATH):
        print(f"DLQ file not found: {DLQ_PATH}")
        ctx["ti"].xcom_push(key="messages", value=[])
        return 0

    with open(DLQ_PATH, "r") as f:
        messages = [json.loads(line) for line in f if line.strip()]

    print(f"Read {len(messages)} messages from DLQ")
    ctx["ti"].xcom_push(key="messages", value=messages)
    return len(messages)


def validate_messages(**ctx):
    """Filter messages: keep only those with required fields and valid amount."""
    messages = ctx["ti"].xcom_pull(key="messages", task_ids="read_dlq")

    valid, invalid = [], []
    required_fields = {"transaction_id", "event_time", "from_bank", "from_account",
                       "to_bank", "to_account", "amount_paid", "pay_currency",
                       "amount_received", "recv_currency", "payment_format"}

    for msg in messages:
        if required_fields.issubset(msg.keys()) and msg.get("amount_paid", 0) > 0:
            valid.append(msg)
        else:
            invalid.append(msg)

    print(f"Valid: {len(valid)}  |  Invalid (dropped): {len(invalid)}")
    ctx["ti"].xcom_push(key="valid", value=valid)
    ctx["ti"].xcom_push(key="invalid", value=invalid)


def republish_to_kafka(**ctx):
    """
    Publish valid messages back to Kafka topic
    """

    valid = ctx["ti"].xcom_pull(key="valid", task_ids="validate_messages")
    if not valid:
        print("No valid messages to republish")
        return

    with open(AVRO_SCHEMA_PATH, "r") as f:
        schema_str = f.read()

    schema_registry_client = SchemaRegistryClient({"url": SCHEMA_REGISTRY_URL})
    avro_serializer = AvroSerializer(schema_registry_client, schema_str)

    producer = SerializingProducer({
        "bootstrap.servers": KAFKA_BROKERS,
        "key.serializer": StringSerializer("utf_8"),
        "value.serializer": avro_serializer,
        "acks": "all",
        "enable.idempotence": True,
    })

    for msg in valid:
        # Strip DLQ-only metadata — not part of the Avro contract.
        record = {k: v for k, v in msg.items() if k not in DLQ_META_KEYS}
        # Same partition key as the producers: (bank, account), never the bare
        # account — replaying under a different key would split a sender's
        # velocity state across partitions.
        producer.produce(
            topic=KAFKA_TOPIC,
            key=f"{record['from_bank']}_{record['from_account']}",
            value=record,
        )
        producer.poll(0)

    producer.flush()
    print(f"Republished {len(valid)} messages to {KAFKA_TOPIC}")


def archive_processed(**ctx):
    """Append processed messages to archive file and clear DLQ."""
    valid   = ctx["ti"].xcom_pull(key="valid",   task_ids="validate_messages")
    invalid = ctx["ti"].xcom_pull(key="invalid", task_ids="validate_messages")

    entry = {
        "archived_at":     datetime.utcnow().isoformat(),
        "republished":     len(valid),
        "dropped_invalid": len(invalid),
        "messages":        valid + invalid,
    }

    with open(ARCHIVE_PATH, "a") as f:
        f.write(json.dumps(entry) + "\n")

    open(DLQ_PATH, "w").close()
    print(f"Archived {len(valid) + len(invalid)} messages. DLQ cleared.")


with DAG(
    dag_id="reprocess_dlq",
    default_args=default_args,
    description="Manual DLQ reprocessing: read → validate → republish → archive",
    schedule_interval=None,
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["dlq", "kafka", "ops"],
) as dag:

    t_read      = PythonOperator(task_id="read_dlq",           python_callable=read_dlq)
    t_validate  = PythonOperator(task_id="validate_messages",  python_callable=validate_messages)
    t_republish = PythonOperator(task_id="republish_to_kafka", python_callable=republish_to_kafka)
    t_archive   = PythonOperator(task_id="archive_processed",  python_callable=archive_processed)

    t_read >> t_validate >> t_republish >> t_archive
