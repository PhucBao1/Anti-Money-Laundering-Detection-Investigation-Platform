# The Kafka bootstrap server the confluent-kafka clients point at. Event Hubs' Kafka endpoint is
# always the namespace host on port 9093 over SASL_SSL.
output "kafka_bootstrap" {
  value = "${azurerm_eventhub_namespace.this.name}.servicebus.windows.net:9093"
}

# SASL/PLAIN connection string. Username is the literal "$ConnectionString"; this value is the
# password. Goes to Key Vault, never to a container env var in the clear.
output "kafka_connection_string" {
  value     = azurerm_eventhub_namespace_authorization_rule.app.primary_connection_string
  sensitive = true
}

output "namespace_name" {
  value = azurerm_eventhub_namespace.this.name
}
