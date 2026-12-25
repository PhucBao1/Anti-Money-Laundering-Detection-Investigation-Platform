# Confluent's image with an entrypoint that builds the SASL_SSL JAAS config from a
# secret at start. PLAINTEXT is unaffected.
FROM confluentinc/cp-schema-registry:8.2.0

COPY services/schema_registry/entrypoint.sh /entrypoint.sh
USER root
RUN chmod +x /entrypoint.sh
USER appuser

ENTRYPOINT ["/entrypoint.sh"]
