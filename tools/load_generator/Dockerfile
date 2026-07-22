FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Copy thư viện dùng chung
COPY libs/ /app/libs/

# Copy và cài đặt requirements
COPY tools/load_generator/requirements.txt /app/tools/load_generator/
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r /app/tools/load_generator/requirements.txt

# Copy source code
COPY tools/load_generator/ /app/tools/load_generator/

# Bảo mật non-root
RUN useradd -m appuser && chown -R appuser:appuser /app
USER appuser

# Stay at /app: src/main.py resolves libs/ and the Avro schema relative to the
# repo root, and the dataset is expected as a bind mount at /app/data.
WORKDIR /app

# Broker/registry/dataset come from env (KAFKA_BROKER, SCHEMA_REGISTRY_URL,
# AML_DATASET) so the same image runs from the host or inside compose.
CMD ["python", "tools/load_generator/src/main.py"]