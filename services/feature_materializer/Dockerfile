FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app/libs/fincrime_core/src:/app/services/feature_materializer/src"

RUN useradd -m appuser

WORKDIR /app

# Pinned dependencies first, so source changes reuse this layer. `make lock` regenerates them.
COPY services/feature_materializer/requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -r /tmp/requirements.lock

COPY --chown=appuser:appuser libs/ /app/libs/
COPY --chown=appuser:appuser services/feature_materializer/ /app/services/feature_materializer/

USER appuser

CMD ["python", "-m", "feature_materializer.main"]
