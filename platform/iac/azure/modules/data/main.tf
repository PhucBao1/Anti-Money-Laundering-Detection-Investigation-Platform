# The three stores the platform reads and writes: Postgres (cases + the RAG corpus), Redis (the
# online feature store in the scoring hot path), and a data-lake storage account (the Iceberg
# lakehouse). All at the cheapest tier that still measures — this is a demo, not a fleet.

# ==================================================================================================
# POSTGRES FLEXIBLE SERVER  —  cases + alert_vectors + regulatory_chunks (pgvector)
# ==================================================================================================
# The same schema the local demo proved against, on a managed server. The one Azure-specific step is
# ALLOWLISTING the vector extension: on Flexible Server `CREATE EXTENSION vector` fails unless the
# extension is in `azure.extensions` first. The app's init_schema() still runs the CREATE EXTENSION —
# this just makes Azure permit it.

resource "azurerm_postgresql_flexible_server" "this" {
  name                = "${var.name}-pg-${var.suffix}"
  resource_group_name = var.resource_group_name
  location            = var.location

  version    = "16"
  sku_name   = var.sku
  storage_mb = 32768 # 32 GB, the Flexible Server minimum — far more than the corpus needs

  administrator_login    = var.admin_login
  administrator_password = var.admin_password

  # A demo. No zone-redundant HA (that doubles the bill for a server that lives an afternoon), 7-day
  # backups off the free floor.
  backup_retention_days = 7
  zone                  = "1"

  # AAD auth on, so the apps' managed identity can connect without the password ever reaching a
  # container; password auth stays enabled for the one-time schema bootstrap.
  authentication {
    active_directory_auth_enabled = true
    password_auth_enabled         = true
    tenant_id                     = var.tenant_id
  }

  tags = var.tags

  lifecycle {
    ignore_changes = [zone] # Azure may relocate the server's zone; not worth a perpetual diff
  }
}

# THE pgvector ALLOWLIST. Without this, the app's `CREATE EXTENSION vector` returns
# "extension vector is not allow-listed" and every RAG query fails.
resource "azurerm_postgresql_flexible_server_configuration" "vector" {
  name      = "azure.extensions"
  server_id = azurerm_postgresql_flexible_server.this.id
  value     = "VECTOR"
}

resource "azurerm_postgresql_flexible_server_database" "cases" {
  name      = "fraud_cases"
  server_id = azurerm_postgresql_flexible_server.this.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}

# Container Apps egress IPs are dynamic, so for a short-lived demo the pragmatic firewall rule is
# "allow Azure services" rather than a private VNet + private endpoint (which is the production answer
# and adds a NAT gateway's worth of cost and setup). Documented as a demo shortcut, not a default.
resource "azurerm_postgresql_flexible_server_firewall_rule" "azure_services" {
  name             = "allow-azure-services"
  server_id        = azurerm_postgresql_flexible_server.this.id
  start_ip_address = "0.0.0.0"
  end_ip_address   = "0.0.0.0" # the Azure convention for "Azure-internal traffic only"
}

# ==================================================================================================
# REDIS  —  the online feature store, on the scoring latency path
# ==================================================================================================
resource "azurerm_managed_redis" "this" {
  name                = "${var.name}-redis-${var.suffix}"
  resource_group_name = var.resource_group_name
  location            = var.location
  sku_name            = "Balanced_B0"

  # No replica; a demo cache does not need HA, and this is cheaper. Cannot be changed later
  # without recreating the instance — fine for a first deploy, not for a live one.
  high_availability_enabled = false

  default_database {
    access_keys_authentication_enabled = true        # the app authenticates with REDIS_KEY, not Entra ID
    clustering_policy                  = "NoCluster" # matches the simple (non-cluster-aware) client
    eviction_policy                    = "VolatileLRU"
  }

  tags = var.tags
}

# ==================================================================================================
# STORAGE (ADLS Gen2)  —  the Iceberg lakehouse
# ==================================================================================================
resource "azurerm_storage_account" "lake" {
  name                     = "${var.prefix}lake${var.suffix}" # globally unique, <=24 chars, alphanumeric
  resource_group_name      = var.resource_group_name
  location                 = var.location
  account_tier             = "Standard"
  account_replication_type = "LRS" # locally redundant is the cheapest and fine for a demo
  is_hns_enabled           = true  # hierarchical namespace = ADLS Gen2, what a lakehouse wants
  min_tls_version          = "TLS1_2"
  tags                     = var.tags
}

resource "azurerm_storage_container" "warehouse" {
  name                  = "warehouse"
  storage_account_id    = azurerm_storage_account.lake.id
  container_access_type = "private"
}

# The apps' identity may read and write the lake.
resource "azurerm_role_assignment" "lake_rw" {
  scope                = azurerm_storage_account.lake.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = var.identity_principal_id
}
