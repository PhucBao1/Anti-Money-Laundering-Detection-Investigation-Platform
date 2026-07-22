import json
import logging
import os
from datetime import datetime, timezone

from services.ingestion_api.src.core.config import settings


os.makedirs("data", exist_ok=True)


dlq_logger = logging.getLogger("dead_letter_queue")
dlq_logger.setLevel(logging.ERROR)

handler = logging.FileHandler(settings.DLQ_FILE_PATH)
handler.setFormatter(logging.Formatter("%(message)s"))

if not dlq_logger.handlers:
    dlq_logger.addHandler(handler)


def write_to_dlq(topic: str, error: str, transaction: dict):
    """
    Persist the full original transaction (not just topic+error) so
    reprocess_dlq.py can actually republish it. Business fields stay at
    top level (reprocess_dlq.py's validate_messages checks them directly);
    DLQ metadata is namespaced under _dlq_* to avoid colliding with the
    Avro schema field names.
    """
    record = {
        **transaction,
        "_dlq_topic": topic,
        "_dlq_error": error,
        "_dlq_failed_at": datetime.now(timezone.utc).isoformat(),
    }
    dlq_logger.error(json.dumps(record, default=str))