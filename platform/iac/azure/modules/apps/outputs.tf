# The two public endpoints the load test hits — the URLs that produce the numbers.
output "serving_url" {
  value       = "https://${azurerm_container_app.serving.ingress[0].fqdn}"
  description = "Scoring endpoint. The latency / RPS target."
}

output "ingestion_url" {
  value       = "https://${azurerm_container_app.ingestion.ingress[0].fqdn}"
  description = "Ingestion endpoint. The throughput target."
}

output "case_manager_internal_fqdn" {
  value = azurerm_container_app.case_manager.ingress[0].fqdn
}
