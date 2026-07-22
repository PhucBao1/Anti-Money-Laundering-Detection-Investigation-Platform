# The resource group everything hangs off, and the observability workspace everything logs to.
#
# WHY THIS IS ITS OWN MODULE
# One resource group holds the whole demo, so `terraform destroy` (or, in a hurry, deleting the RG in
# the portal) takes ALL of it and leaves nothing billing. And Log Analytics is created first because
# Container Apps, App Insights and diagnostic settings all point at it — the sink has to exist before
# the things that drain into it.

resource "azurerm_resource_group" "this" {
  name     = "${var.name}-rg"
  location = var.location
  tags     = var.tags
}

resource "azurerm_log_analytics_workspace" "this" {
  name                = "${var.name}-logs"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location

  sku               = "PerGB2018"
  retention_in_days = 30
  # A latency demo can generate a surprising amount of log volume under load. Cap the daily ingestion
  # so a runaway load test cannot quietly run up an observability bill — the numbers we want are
  # percentiles, and those do not need every request logged forever.
  daily_quota_gb = 1

  tags = var.tags
}

# Workspace-based Application Insights: this is where RPS, latency percentiles (p50/p95/p99) and
# failure rate come from without instrumenting anything by hand — Container Apps and the FastAPI
# services report here, and it is the source of the "nice numbers" the demo exists to produce.
resource "azurerm_application_insights" "this" {
  name                = "${var.name}-appi"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  workspace_id        = azurerm_log_analytics_workspace.this.id
  application_type    = "web"
  tags                = var.tags
}
