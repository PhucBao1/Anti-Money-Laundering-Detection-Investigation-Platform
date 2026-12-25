from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from prometheus_client import make_asgi_app

from fincrime_core.observability.tracing import setup_tracing
from model_serving.api.routes import router
from model_serving.core.config import settings
from model_serving.services import kafka_alert_service, rules_engine

# /api/v1/decide runs on this pool (see routes.py's run_in_threadpool call) — anyio's default
# cap is 40 concurrent threads, shared across every request the process is handling. A load test
# showed p95/p99 growing under concurrency even though every measured pipeline stage (Redis
# fetch, SHAP, model inference) stayed flat at a few ms — the gap was requests queued waiting
# for a free thread, not compute. 200 gives real headroom above the KEDA scale-out threshold (50
# concurrent requests/replica, see modules/apps/main.tf) so a replica saturates on CPU/IO before
# it saturates on thread count.
THREADPOOL_CAPACITY = 200


@asynccontextmanager
async def lifespan(_app: FastAPI):
    anyio.to_thread.current_default_thread_limiter().total_tokens = THREADPOOL_CAPACITY
    kafka_alert_service.start()
    # Read before the first payment, or that one would be scored by the built-in rules.
    rules_engine.reload()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    lifespan=lifespan,
)

setup_tracing(app, service_name="fraud-scoring-api")

app.include_router(router)

# Prometheus metrics endpoint
metrics_app = make_asgi_app()
app.mount("/metrics", metrics_app)


@app.get("/health")
def health():
    """Liveness: the process is up. Restarting it would not fix anything else."""
    return {"status": "ok"}


@app.get("/ready")
def ready():
    """
    Readiness: the model is loaded, so this pod can actually score.

    The old `/readiness` returned `{"status": "ready"}` unconditionally. The model is
    lazy-loaded on the first request, so a pod would accept traffic before it had a
    model — the first requests would either stall behind a cold load or fail on a
    missing artifact, with the load balancer none the wiser.

    Touching the bundle here also warms it, so the first real request does not pay
    for the load.
    """
    from model_serving.services.ensemble_service import get_bundle
    from model_serving.services.inference_service import warm_up

    try:
        get_bundle()
        warm_up()
    except Exception as exc:
        return JSONResponse(status_code=503,
                            content={"status": "NOT_READY", "reason": str(exc)})
    return {"status": "READY"}
