# Azure Managed Grafana, wired to Azure Monitor (Log Analytics + Application Insights) — the
# reliable path. Managed Grafana ships a built-in Azure Monitor data source that needs no API token
# or extra provider once the identity has read access; that is the entire reason this is the design,
# not a Prometheus scrape of the Container Apps.
#
# THE HONEST LIMIT, WRITTEN DOWN RATHER THAN HIDDEN
# --------------------------------------------------
# Azure Container Apps has no pod-level service discovery the way AKS does — a Prometheus scrape of
# a Container App's own FQDN load-balances across replicas and reliably samples only ONE of them per
# scrape (see Microsoft Q&A on this exact limitation). That means the CUSTOM prometheus_client
# counters this platform defines (llm_ungrounded_total, gnn_embedding_hits_total, block_rate, ...)
# do NOT reliably reach Grafana through a Prometheus data source on Container Apps today.
#
# What DOES reach Grafana reliably, because it goes through the Azure Monitor OpenTelemetry exporter
# wired in libs/fincrime_core/src/fincrime_core/observability/tracing.py: every HTTP request's latency, status code, and dependency
# calls between apps — auto-captured, no extra code. RPS / p50-p99 / error-rate / replica-count
# dashboards are real. The custom business counters are visible by curling each app's own /metrics
# endpoint directly (still real Prometheus text, just not funneled into Grafana automatically) — see
# docs/azure_deploy_checklist.md for exactly which counters and how to pull them for a demo screenshot.

resource "azurerm_dashboard_grafana" "this" {
  name                = "${var.name}-grafana"
  resource_group_name = var.resource_group_name
  location            = var.location

  # No `sku` argument: "Essential" looked like the cheap tier this should run on, but this
  # subscription/region rejects it outright (SkuIsNotSupported, found live) — "Standard" is the
  # only value Azure will actually accept here, so there is nothing to select. Standard alone ran
  # up ~$6 in under a day, well past the "~$0.01/hr, Essential tier" costing in
  # docs/azure_deploy_checklist.md — that number does not hold in this subscription. This is why
  # deploy_grafana defaults to false: only turn it on for the session you're actually capturing
  # dashboard screenshots in, then destroy it again.
  grafana_major_version             = "12" # v11 is no longer offered on the Standard SKU (valid: 12, 13)
  api_key_enabled                   = true # simplest path to a demo screenshot; disable for anything longer-lived
  public_network_access_enabled     = true # a demo needs the URL to just open in a browser
  deterministic_outbound_ip_enabled = false

  identity {
    type = "SystemAssigned"
  }

  tags = var.tags
}

# Grafana's own managed identity needs read access to query Azure Monitor / Log Analytics —
# without this role, the built-in data source authenticates but every query returns empty.
resource "azurerm_role_assignment" "grafana_monitoring_reader" {
  scope                = var.resource_group_id
  role_definition_name = "Monitoring Reader"
  principal_id         = azurerm_dashboard_grafana.this.identity[0].principal_id
}
