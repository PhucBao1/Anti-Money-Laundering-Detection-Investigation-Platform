# Azure Load Testing — the thing that MANUFACTURES the numbers. It runs tests/load/locustfile.py
# from Azure's own load generators against the serving and ingestion endpoints, ramps virtual
# users (StagedLoadShape: 50->100->200->300->500), and reports RPS, response-time percentiles
# (p50/p90/p99) and error rate as first-class results.
#
# WHY A MANAGED LOAD TESTER AND NOT `ab`/`wrk` FROM A LAPTOP
# A latency number measured from a laptop in one country to a service in another measures the
# internet, not the service. Azure Load Testing runs INSIDE Azure, in or near the same region, so the
# p99 it reports is the service's p99 — and it scales the load beyond what a single client machine
# can generate, which is the whole point of a throughput claim.
#
# The resource is the rig; the Locust script is uploaded to it after the endpoints exist — see
# tests/load/README.md. Kept as its own module so it can be created last and destroyed first,
# since it only bills while a test actually runs.

resource "azurerm_load_test" "this" {
  name                = "${var.name}-loadtest"
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags

  # System-assigned identity so the load test can read secrets / endpoints it is pointed at without a
  # static credential of its own.
  identity {
    type = "SystemAssigned"
  }
}
