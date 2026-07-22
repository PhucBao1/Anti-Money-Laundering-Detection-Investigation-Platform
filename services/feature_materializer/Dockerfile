FROM python:3.10-slim

WORKDIR /app

# Thiết lập biến môi trường để Python không tạo file .pyc và in log trực tiếp
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app"

# [SỬA LỖI SLIM] Cài C-compiler và thư viện Kafka, sau đó dọn dẹp cache ngay để nhẹ image
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    librdkafka-dev \
    && rm -rf /var/lib/apt/lists/*

COPY ./services/feature_materializer /app/services/feature_materializer

RUN pip install --no-cache-dir -r  /app/services/feature_materializer/requirements.txt

CMD ["python", "services/feature_materializer/src/main.py"]