from fastapi import FastAPI
from prometheus_client import make_asgi_app

from services.ingestion_api.src.api.routes import router
from services.ingestion_api.src.core.config import settings
from services.ingestion_api.src.core.logging import setup_logger
from services.ingestion_api.src.services.kafka_service import lifespan
from libs.observability.tracing import setup_tracing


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