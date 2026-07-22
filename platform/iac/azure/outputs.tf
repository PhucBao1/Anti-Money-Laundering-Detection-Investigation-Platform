output "resource_group" {
  value       = module.foundation.resource_group_name
  description = "The one resource group. `az group delete -n <this> --yes` is the emergency teardown."
}

output "location" {
  value = module.foundation.location
}

output "acr_login_server" {
  value       = module.security.acr_login_server
  description = "Push images here (docker push <this>/model-serving:<tag>) before the apps can pull them."
}

output "serving_url" {
  value       = module.apps.serving_url
  description = "The scoring endpoint — the latency / RPS target for the load test."
}

output "ingestion_url" {
  value       = module.apps.ingestion_url
  description = "The ingestion endpoint — the throughput target."
}

output "kafka_bootstrap" {
  value       = module.messaging.kafka_bootstrap
  description = "Event Hubs Kafka bootstrap server."
}

output "postgres_fqdn" {
  value       = module.data.postgres_fqdn
  description = "Postgres host. Bootstrap the schema once: psql against this with the admin creds in Key Vault."
}

output "load_test_name" {
  value       = module.loadtest.load_test_name
  description = "Azure Load Testing resource — upload the JMeter plan here and run it."
}

output "grafana_endpoint" {
  value       = var.deploy_grafana ? module.grafana[0].endpoint : null
  description = "Grafana URL. Sign in with the Azure account used to deploy (AAD auth, no separate login). Null when deploy_grafana is false."
}
