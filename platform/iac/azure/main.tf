# Root composition. Each module is one concern; this file wires them and passes the shared name stem,
# location and tags down so every resource lands in one resource group with one tag set.
#
# Order is by dependency, not importance: foundation first (the RG + log sink everything needs),
# then the cost tripwire, then registry/security (the identity the apps assume), data + messaging
# (the stores the apps talk to), the secrets those produce, the apps themselves, and finally the
# load-test rig that measures them.

module "foundation" {
  source   = "./modules/foundation"
  name     = local.name
  location = var.location
  tags     = local.tags
}

module "cost" {
  source            = "./modules/cost"
  name              = local.name
  resource_group_id = module.foundation.resource_group_id
  amount_usd        = var.budget_amount_usd
  alert_emails      = var.budget_alert_emails
}

module "security" {
  source              = "./modules/security"
  name                = local.name
  prefix              = var.prefix
  suffix              = local.suffix
  resource_group_name = module.foundation.resource_group_name
  location            = var.location
  tags                = local.tags
}

# The Postgres admin password is GENERATED, never written in a tfvars file. It lands in Key Vault and
# in the connection string the app reads from Key Vault; it never appears in a container's env.
resource "random_password" "postgres" {
  length           = 24
  special          = true
  override_special = "!#$%*-_=+"
}

module "data" {
  source                = "./modules/data"
  name                  = local.name
  prefix                = var.prefix
  suffix                = local.suffix
  resource_group_name   = module.foundation.resource_group_name
  location              = var.location
  tenant_id             = data.azurerm_client_config.root.tenant_id
  identity_principal_id = module.security.identity_principal_id
  sku                   = var.postgres_sku
  admin_login           = "amladmin"
  admin_password        = random_password.postgres.result
  tags                  = local.tags
}

module "messaging" {
  source              = "./modules/messaging"
  name                = local.name
  suffix              = local.suffix
  resource_group_name = module.foundation.resource_group_name
  location            = var.location
  capacity            = var.eventhubs_capacity
  tags                = local.tags
}

data "azurerm_client_config" "root" {}

# ---- secrets: every credential an app needs, in Key Vault, referenced by the apps by id -----------
# These depend on the operator's "Secrets Officer" role from the security module. RBAC can take a
# minute to propagate after assignment; if a first apply fails writing a secret with a 403, re-run —
# the second apply succeeds once the role has landed (noted in the README).

locals {
  cases_dsn = "postgresql://amladmin:${urlencode(random_password.postgres.result)}@${module.data.postgres_fqdn}:5432/${module.data.postgres_database}?sslmode=require"
}

resource "azurerm_key_vault_secret" "redis_key" {
  name         = "redis-key"
  value        = module.data.redis_primary_key
  key_vault_id = module.security.key_vault_id
}

resource "azurerm_key_vault_secret" "kafka_connection" {
  name         = "kafka-connection"
  value        = module.messaging.kafka_connection_string
  key_vault_id = module.security.key_vault_id
}

resource "azurerm_key_vault_secret" "cases_dsn" {
  name         = "cases-dsn"
  value        = local.cases_dsn
  key_vault_id = module.security.key_vault_id
}

resource "azurerm_key_vault_secret" "postgres_password" {
  name         = "postgres-admin-password"
  value        = random_password.postgres.result
  key_vault_id = module.security.key_vault_id
}

# serving and ingestion both ship a HARDCODED FALLBACK ("fraud-detection-secret-key") in their own
# Pydantic settings, for local dev with no .env. Neither app's Terraform ever overrode it — both
# public-ingress endpoints were about to go live on Azure protected by a key visible in this repo's
# source. Generated and injected the same way the Postgres password is: never in a tfvars file.
resource "random_password" "api_key" {
  length  = 32
  special = false # this rides an HTTP header value; keep it alphanumeric
}

resource "azurerm_key_vault_secret" "api_key" {
  name         = "api-key"
  value        = random_password.api_key.result
  key_vault_id = module.security.key_vault_id
}

# Fixes the daily random sample below the alert threshold. Predictable draws would defeat it.
resource "random_password" "sample_seed" {
  length  = 48
  special = false
}

resource "azurerm_key_vault_secret" "sample_seed" {
  name         = "sample-seed"
  value        = random_password.sample_seed.result
  key_vault_id = module.security.key_vault_id
}

module "apps" {
  source                         = "./modules/apps"
  name                           = local.name
  resource_group_name            = module.foundation.resource_group_name
  location                       = var.location
  tags                           = local.tags
  log_analytics_workspace_id     = module.foundation.log_analytics_workspace_id
  identity_id                    = module.security.identity_id
  acr_login_server               = module.security.acr_login_server
  image_tag                      = var.image_tag
  redis_hostname                 = module.data.redis_hostname
  redis_ssl_port                 = module.data.redis_ssl_port
  kafka_bootstrap                = module.messaging.kafka_bootstrap
  app_insights_connection_string = module.foundation.app_insights_connection_string
  oidc_issuer                    = var.oidc_issuer
  deploy_llm                     = var.deploy_llm
  deploy_llm_gpu                 = var.deploy_llm_gpu
  lake_storage_account_id        = module.data.lake_account_id
  lake_storage_account_name      = module.data.lake_account_name
  lake_storage_account_key       = module.data.lake_account_key

  secret_ids = {
    "redis-key"        = azurerm_key_vault_secret.redis_key.versionless_id
    "kafka-connection" = azurerm_key_vault_secret.kafka_connection.versionless_id
    "cases-dsn"        = azurerm_key_vault_secret.cases_dsn.versionless_id
    "api-key"          = azurerm_key_vault_secret.api_key.versionless_id
    "sample-seed"      = azurerm_key_vault_secret.sample_seed.versionless_id
  }
}

module "loadtest" {
  source              = "./modules/loadtest"
  name                = local.name
  resource_group_name = module.foundation.resource_group_name
  location            = var.location
  tags                = local.tags
}

module "grafana" {
  count               = var.deploy_grafana ? 1 : 0
  source              = "./modules/grafana"
  name                = local.name
  resource_group_name = module.foundation.resource_group_name
  resource_group_id   = module.foundation.resource_group_id
  location            = var.location
  tags                = local.tags
}
