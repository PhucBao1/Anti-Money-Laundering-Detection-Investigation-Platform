import logging

from services.ingestion_api.src.services.kafka_service import publish_transaction

logger = logging.getLogger(__name__)


def process_transaction(transaction):
    payload = transaction.model_dump()

    publish_transaction(payload)

    logger.info(
        f"Transaction accepted: {transaction.transaction_id}"
    )