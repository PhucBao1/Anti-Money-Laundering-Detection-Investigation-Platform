import logging

from services.ingestion_api.src.services.kafka_service import publish_transaction

logger = logging.getLogger(__name__)


async def process_transaction(transaction) -> None:
    await publish_transaction(transaction.model_dump())
    logger.info("transaction accepted: %s", transaction.transaction_id)
