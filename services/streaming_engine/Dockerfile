FROM flink:1.19.1-scala_2.12-java17

USER root

# PYTHONUNBUFFERED: a crash must not take the traceback with it.
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYFLINK_CLIENT_EXECUTABLE=python3 \
    PYTHONPATH=/opt/flink/usrlib/services/streaming_engine/src

RUN apt-get update && \
    apt-get install -y python3 python3-pip python3-dev build-essential curl && \
    ln -s /usr/bin/python3 /usr/bin/python && \
    rm -rf /var/lib/apt/lists/*

# Connectors, pinned by checksum. The Kafka jar provides `kafka` and `upsert-kafka`; the Avro one
# reads the transaction_v2 contract; the rest write Iceberg.
COPY services/streaming_engine/connectors.sha256 /opt/flink/lib/
RUN cd /opt/flink/lib && M=https://repo1.maven.org/maven2/org && \
    curl -fsSL --remote-name-all \
      $M/apache/flink/flink-sql-connector-kafka/3.3.0-1.19/flink-sql-connector-kafka-3.3.0-1.19.jar \
      $M/apache/flink/flink-sql-avro-confluent-registry/1.19.1/flink-sql-avro-confluent-registry-1.19.1.jar \
      $M/apache/iceberg/iceberg-flink-runtime-1.19/1.6.1/iceberg-flink-runtime-1.19-1.6.1.jar \
      $M/apache/iceberg/iceberg-aws-bundle/1.6.1/iceberg-aws-bundle-1.6.1.jar \
      $M/postgresql/postgresql/42.7.3/postgresql-42.7.3.jar \
      $M/apache/flink/flink-shaded-hadoop-2-uber/2.8.3-10.0/flink-shaded-hadoop-2-uber-2.8.3-10.0.jar && \
    sha256sum -c connectors.sha256

WORKDIR /opt/flink/usrlib

COPY services/streaming_engine/requirements.txt /tmp/requirements.txt
RUN pip3 install --no-cache-dir -r /tmp/requirements.txt

COPY services/streaming_engine/ services/streaming_engine/

RUN mkdir -p /flink-state/checkpoints /flink-state/savepoints && \
    chown -R flink:flink /flink-state /opt/flink/usrlib

USER flink
