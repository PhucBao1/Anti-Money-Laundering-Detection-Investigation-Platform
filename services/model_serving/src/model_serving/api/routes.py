import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Security
from fastapi.security import APIKeyHeader
from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from fincrime_core.contracts.transaction import TransactionRequest
from model_serving.core.config import settings
from model_serving.core.metrics import BLOCKED_TRANSACTIONS, INFERENCE_LATENCY, REQUEST_COUNT
from model_serving.services.inference_service import decide

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def verify_api_key(key: str = Security(api_key_header)):
    if not secrets.compare_digest((key or "").encode(), settings.API_KEY.encode()):
        raise HTTPException(status_code=403, detail="Invalid or missing API key")
    return key


@router.post("/api/v1/decide")
@limiter.limit("1000/minute")
async def fraud_decision(
    request: Request,
    tx: TransactionRequest,
    _: str = Depends(verify_api_key),
):
    start = time.time()
    REQUEST_COUNT.inc()

    # transaction_id is optional on the wire; the audit event and the response need one.
    tx = tx.with_derived_id()
    # decide() is synchronous, blocking Redis/Feast/SHAP/Kafka work with no `await` anywhere
    # inside it — calling it directly on an async route ran every one of those calls on the
    # single event-loop thread, so concurrent requests queued one-at-a-time on one process
    # instead of running in parallel. Found live: a load test showed every pipeline stage
    # (feature retrieval, SHAP, model inference) staying flat at a few ms as concurrency rose
    # from 50 to 300 users, while total request duration grew from 26ms to 1072ms — the growth
    # was 100% queueing, not compute. run_in_threadpool is the same mechanism FastAPI uses
    # internally for a plain `def` route; explicit here so it's auditable and easy to swap for a
    # dedicated inference process/service later without touching the route signature again.
    result = await run_in_threadpool(decide, tx)

    latency_ms = (time.time() - start) * 1000
    INFERENCE_LATENCY.observe(latency_ms)

    if result["decision"] == "BLOCK":
        BLOCKED_TRANSACTIONS.inc()

    return {
        "transaction_id": tx.transaction_id,
        "decision":       result["decision"],
        "risk_score":     result["risk_score"],
        "top_features":   result["top_features"],
        "rule_hits":      result["rule_hits"],
        "rules_version":  result["rules_version"],
        "latency_ms":     round(latency_ms, 2),
        "scores":         result["scores"],
        "missing_features": result["missing_features"],
    }
