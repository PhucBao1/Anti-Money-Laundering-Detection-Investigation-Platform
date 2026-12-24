FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app/libs/fincrime_core/src:/app/services/case_manager/src"

RUN useradd -m appuser

WORKDIR /app

# Pinned dependencies first, so source changes reuse this layer. `make lock` regenerates them.
COPY services/case_manager/requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -r /tmp/requirements.lock

COPY --chown=appuser:appuser libs/ /app/libs/
COPY --chown=appuser:appuser services/case_manager/ /app/services/case_manager/

# regulatory.py reads the corpus from <repo_root>/data/regulatory, which is /app here.
COPY --chown=appuser:appuser data/regulatory/ /app/data/regulatory/

USER appuser

EXPOSE 8002

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8002/health')"]

# Runs the API only. The Kafka consumer is a separate process:
# python -m case_manager.consumer
CMD ["uvicorn", "case_manager.api:app", "--host", "0.0.0.0", "--port", "8002"]
