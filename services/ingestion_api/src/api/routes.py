import secrets

from fastapi import APIRouter, Depends, HTTPException, Security
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from libs.schemas.pydantic_models.transaction import TransactionRequest
from services.ingestion_api.src.services.ingestion_service import process_transaction
from services.ingestion_api.src.services.kafka_service import PublishError, is_ready
from services.ingestion_api.src.core.config import settings
from services.ingestion_api.src.core.metrics import REQUEST_COUNTER

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def verify_api_key(key: str = Security(api_key_header)):
    if not secrets.compare_digest((key or "").encode(), settings.API_KEY.encode()):
        raise HTTPException(status_code=403, detail="Invalid or missing API key")
    return key


@router.get("/health")
async def health_check():
    """Liveness: the process is up. Restarting it would not help anything."""
    return {"status": "UP"}


@router.get("/ready")
async def readiness_check():
    """Readiness: this pod has a producer to publish with."""
    if not is_ready():
        return JSONResponse(status_code=503, content={"status": "NOT_READY", "kafka": "down"})
    return {"status": "READY"}


@router.post("/api/v1/transactions", status_code=202)
@limiter.limit("2000/minute")
async def ingest_transaction(
    request: Request,
    tx: TransactionRequest,
    _: str = Depends(verify_api_key),
):
    """Accept one transaction. 202 means Kafka has stored it.

    503 means it was not accepted. Send it again: the id is derived from the content, so a
    repeat is not counted twice.
    """
    REQUEST_COUNTER.inc()

    tx = tx.with_derived_id()

    try:
        await process_transaction(tx)
    except PublishError:
        return JSONResponse(
            status_code=503,
            content={"status": "not_accepted", "transaction_id": tx.transaction_id},
            headers={"Retry-After": "5"},
        )

    return JSONResponse(
        status_code=202,
        content={"status": "accepted", "transaction_id": tx.transaction_id},
    )
