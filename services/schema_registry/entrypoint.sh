#!/bin/bash
# The base image cannot interpolate a secret into SASL_JAAS_CONFIG, so build it here.
set -euo pipefail

if [ "${KAFKA_SECURITY_PROTOCOL:-PLAINTEXT}" = "SASL_SSL" ]; then
  export SCHEMA_REGISTRY_KAFKASTORE_SECURITY_PROTOCOL=SASL_SSL
  export SCHEMA_REGISTRY_KAFKASTORE_SASL_MECHANISM=PLAIN
  export SCHEMA_REGISTRY_KAFKASTORE_SASL_JAAS_CONFIG="org.apache.kafka.common.security.plain.PlainLoginModule required username=\"\$ConnectionString\" password=\"${KAFKA_SASL_PASSWORD:-}\";"
fi

exec /etc/confluent/docker/run
