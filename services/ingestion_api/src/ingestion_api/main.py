from fastapi import FastAPI
from prometheus_client import make_asgi_app

from ingestion_api.api.routes import router
from ingestion_api.core.config import settings
from ingestion_api.core.logging import setup_logger
from ingestion_api.services.kafka_service import lifespan
from fincrime_core.observability.tracing import setup_tracing


setup_logger()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

setup_tracing(app, service_name="fraud-ingestion-api")

app.include_router(router)


metrics_app = make_asgi_app()
app.mount("/metrics", metrics_app)