FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app"

RUN apt-get update && apt-get install -y --no-install-recommends librdkafka-dev build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY tools/chaos_simulator/requirements.txt /app/tools/chaos_simulator/
RUN pip install --no-cache-dir -r tools/chaos_simulator/requirements.txt

COPY tools/chaos_simulator/ /app/tools/chaos_simulator/
COPY libs/ /app/libs/

CMD ["python", "tools/chaos_simulator/scenario_normal.py"]
