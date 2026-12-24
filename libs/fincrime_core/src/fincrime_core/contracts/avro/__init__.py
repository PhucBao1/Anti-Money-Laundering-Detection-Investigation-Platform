"""The Avro schemas on Kafka."""
from pathlib import Path

TRANSACTION_SCHEMA = Path(__file__).with_name("transaction_v2.avsc")
