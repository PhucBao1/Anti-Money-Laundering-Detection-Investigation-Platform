FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app/libs/fincrime_core/src:/app/services/ingestion_api/src"

RUN useradd -m appuser

WORKDIR /app

# Pinned dependencies first, so source changes reuse this layer. `make lock` regenerates them.
COPY services/ingestion_api/requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -r /tmp/requirements.lock

COPY --chown=appuser:appuser libs/ /app/libs/
COPY --chown=appuser:appuser services/ingestion_api/ /app/services/ingestion_api/

# Holds the dead-letter file.
RUN mkdir -p /app/data && chown appuser:appuser /app/data

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/ready')"]

CMD ["uvicorn", "ingestion_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
