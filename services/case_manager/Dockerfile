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

# Layer caching: copy requirements first, install packages, THEN copy source — a source-only change
# does not re-run the (slow) dependency install.
COPY --chown=appuser:appuser libs/ /app/libs/
COPY --chown=appuser:appuser services/case_manager/requirements.txt /app/services/case_manager/

RUN pip install --no-cache-dir --upgrade pip setuptools wheel && \
    cd /app/services/case_manager && \
    pip install --no-cache-dir -r requirements.txt

COPY --chown=appuser:appuser services/case_manager/ /app/services/case_manager/

# The RAG compliance corpus (634 chunked FATF/FinCEN passages, ~600KB) — regulatory.py's
# DEFAULT_CHUNKS resolves to <repo_root>/data/regulatory/chunks.jsonl, and `<repo_root>` here is
# /app (see the COPY layout above), so it has to land at exactly that path or `regulatory.load()`
# finds nothing to embed. Small, static, read-only at runtime — a real asset, not a data volume.
COPY --chown=appuser:appuser data/regulatory/ /app/data/regulatory/

USER appuser

EXPOSE 8002

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8002/health').status==200 else 1)" || exit 1

# The investigation API (api.py) — GET/POST /cases, the operator-facing surface. The Kafka
# CONSUMER (consumer.py) that opens cases from fraud.decisions.audit is a separate process/entrypoint
# (`python -m services.case_manager.src.consumer`); the two do not share a container in this image,
# consistent with the rest of the platform running one process per Container App.
CMD ["uvicorn", "services.case_manager.src.api:app", "--host", "0.0.0.0", "--port", "8002"]
