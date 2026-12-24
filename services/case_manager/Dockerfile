FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app"

RUN useradd -m appuser

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    librdkafka-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install dependencies before copying source, so source changes reuse this layer.
COPY --chown=appuser:appuser libs/ /app/libs/
COPY --chown=appuser:appuser services/case_manager/requirements.txt /app/services/case_manager/

RUN pip install --no-cache-dir --upgrade pip setuptools wheel && \
    cd /app/services/case_manager && \
    pip install --no-cache-dir -r requirements.txt

COPY --chown=appuser:appuser services/case_manager/ /app/services/case_manager/

# regulatory.py reads the corpus from <repo_root>/data/regulatory, which is /app here.
COPY --chown=appuser:appuser data/regulatory/ /app/data/regulatory/

USER appuser

EXPOSE 8002

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8002/health').status==200 else 1)" || exit 1

# Runs the API only. The Kafka consumer is a separate process:
# python -m services.case_manager.src.consumer
CMD ["uvicorn", "services.case_manager.src.api:app", "--host", "0.0.0.0", "--port", "8002"]
