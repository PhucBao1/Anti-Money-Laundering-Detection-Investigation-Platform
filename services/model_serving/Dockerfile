FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app/libs/fincrime_core/src:/app/services/model_serving/src:/app"

RUN useradd -m appuser

WORKDIR /app

# LightGBM needs the OpenMP runtime.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Pinned dependencies first, so source changes reuse this layer. `make lock` regenerates them.
COPY services/model_serving/requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -r /tmp/requirements.lock

COPY --chown=appuser:appuser libs/ /app/libs/
COPY --chown=appuser:appuser ml/feature_repo/ /app/ml/feature_repo/
# Azure loads the nightly embeddings into Redis from this image.
COPY --chown=appuser:appuser pipelines/jobs/materialize_gnn_embeddings.py /app/pipelines/jobs/
COPY --chown=appuser:appuser artifacts/aml_lgbm.pkl /app/artifacts/aml_lgbm.pkl
COPY --chown=appuser:appuser services/model_serving/ /app/services/model_serving/

# Mount points for the audit outbox and the Feast registry. New volumes inherit this ownership.
RUN mkdir -p /app/data /app/ml/feature_repo/data \
    && chown appuser:appuser /app/data /app/ml/feature_repo/data

USER appuser

EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8001/ready')"]

CMD ["uvicorn", "model_serving.main:app", "--host", "0.0.0.0", "--port", "8001"]
