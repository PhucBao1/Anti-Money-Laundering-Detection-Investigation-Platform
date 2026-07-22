# SỬ DỤNG BASE IMAGE CỦA FLINK (Bao gồm sẵn Java 11 và Scala)
FROM flink:1.19.1-scala_2.12-java17

# Chuyển sang quyền root để cài đặt Python
USER root

# Báo cho Linux biết đây là môi trường tự động, đừng hỏi gì cả
ENV DEBIAN_FRONTEND=noninteractive
# A crash before this process's stdout buffer naturally flushes loses the traceback entirely —
# on Azure this looked like CrashLoopBackOff with zero log lines anywhere, ever.
ENV PYTHONUNBUFFERED=1

# =========================================================
# 1. INSTALL PYTHON
# =========================================================
RUN apt-get update && \
    apt-get install -y \
        python3 \
        python3-pip \
        python3-dev \
        build-essential \
        curl && \
    ln -s /usr/bin/python3 /usr/bin/python && \
    rm -rf /var/lib/apt/lists/*

# =========================================================
# 2. FLINK PYTHON ENV
# =========================================================
ENV PYFLINK_CLIENT_EXECUTABLE=python3

WORKDIR /opt/flink/usrlib

# =========================================================
# 3. COPY SHARED LIBS
# =========================================================
COPY libs/ /opt/flink/usrlib/libs/

ENV PYTHONPATH="/opt/flink/usrlib:${PYTHONPATH}"

# =========================================================
# 4. INSTALL PYTHON REQUIREMENTS
# =========================================================
COPY services/streaming_engine/requirements.txt /opt/flink/usrlib/services/streaming_engine/

RUN pip3 install --no-cache-dir -r \
    /opt/flink/usrlib/services/streaming_engine/requirements.txt

# =========================================================
# 5. COPY STREAMING SOURCE CODE
# =========================================================
COPY services/streaming_engine/ /opt/flink/usrlib/services/streaming_engine/

# =========================================================
# 6. FLINK CONNECTORS
# =========================================================

# Kafka. This jar provides both the `kafka` and `upsert-kafka` connectors.
COPY libs/kafka/flink-sql-connector-kafka-3.3.0-1.19.jar \
    /opt/flink/lib/

# Avro + Confluent Schema Registry, for the transaction_v2 contract.
COPY libs/kafka/flink-sql-avro-confluent-registry-1.19.1.jar \
    /opt/flink/lib/


ARG ICEBERG_VERSION=1.6.1
ARG POSTGRES_JDBC_VERSION=42.7.3
ARG FLINK_HADOOP_VERSION=2.8.3-10.0
RUN MAVEN=https://repo1.maven.org/maven2 && \
    curl -fsSL -o /opt/flink/lib/iceberg-flink-runtime-1.19-${ICEBERG_VERSION}.jar \
      ${MAVEN}/org/apache/iceberg/iceberg-flink-runtime-1.19/${ICEBERG_VERSION}/iceberg-flink-runtime-1.19-${ICEBERG_VERSION}.jar && \
    curl -fsSL -o /opt/flink/lib/iceberg-aws-bundle-${ICEBERG_VERSION}.jar \
      ${MAVEN}/org/apache/iceberg/iceberg-aws-bundle/${ICEBERG_VERSION}/iceberg-aws-bundle-${ICEBERG_VERSION}.jar && \
    curl -fsSL -o /opt/flink/lib/postgresql-${POSTGRES_JDBC_VERSION}.jar \
      ${MAVEN}/org/postgresql/postgresql/${POSTGRES_JDBC_VERSION}/postgresql-${POSTGRES_JDBC_VERSION}.jar && \
    curl -fsSL -o /opt/flink/lib/flink-shaded-hadoop-2-uber-${FLINK_HADOOP_VERSION}.jar \
      ${MAVEN}/org/apache/flink/flink-shaded-hadoop-2-uber/${FLINK_HADOOP_VERSION}/flink-shaded-hadoop-2-uber-${FLINK_HADOOP_VERSION}.jar

# =========================================================
# 7. FIX FILE PERMISSIONS
# =========================================================
RUN mkdir -p /flink-state/checkpoints /flink-state/savepoints && \
    chown -R flink:flink /flink-state /opt/flink/usrlib

USER flink

# Lệnh CMD sẽ do docker-compose quyết định (chạy JobManager hoặc TaskManager)