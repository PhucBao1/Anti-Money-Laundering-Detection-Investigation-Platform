output "endpoint" {
  value       = azurerm_dashboard_grafana.this.endpoint
  description = "Open this URL, sign in with the same Azure account used to deploy — Grafana inherits Azure AD auth, no separate login to set up."
}
