# Sử dụng bản slim để giảm kích thước image từ 1GB xuống còn ~150MB
FROM python:3.10-slim

# Thiết lập biến môi trường để Python không tạo file .pyc và in log trực tiếp
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app"

# [BẢO MẬT] Tạo user trước để dùng cho lệnh COPY phía dưới
RUN useradd -m appuser

WORKDIR /app

# [SỬA LỖI SLIM] Cài C-compiler và thư viện Kafka, sau đó dọn dẹp cache ngay để nhẹ image
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    librdkafka-dev \
    && rm -rf /var/lib/apt/lists/*

# [BÍ QUYẾT LAYER CACHING]
# 1. Copy thư viện dùng chung (libs) vào trước
COPY --chown=appuser:appuser libs/ /app/libs

# 2. Copy CHỈ file requirements.txt của app này vào
COPY --chown=appuser:appuser services/ingestion_api/requirements.txt /app/services/ingestion_api/

# 3. Cài đặt dependency (Docker sẽ cache lại bước này nếu requirements.txt không đổi)
# Dòng -e ../../libs/ trong requirements.txt sẽ được pip xử lý hoàn hảo tại đây
RUN pip install --no-cache-dir --upgrade pip setuptools wheel && \
    cd /app/services/ingestion_api && \
    pip install --no-cache-dir -r requirements.txt

# 4. Bây giờ mới copy toàn bộ source code vào (Vì source code thay đổi liên tục)
COPY --chown=appuser:appuser services/ingestion_api/ /app/services/ingestion_api/

# [BẢO MẬT CHUẨN ENTERPRISE]
# KHÔNG BAO GIỜ chạy app bằng quyền root trong Docker
USER appuser

# Chuyển thư mục làm việc vào đúng app
WORKDIR /app/services/ingestion_api

EXPOSE 8000

# `python`, not `curl`: python:3.10-slim ships no curl, so this check could never
# succeed and the container was permanently unhealthy. And `/ready`, not `/health` —
# a live process says nothing about whether it can publish to Kafka.
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/ready').status==200 else 1)" || exit 1

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]