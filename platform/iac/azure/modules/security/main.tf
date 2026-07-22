# Identity, secrets, and the image registry — the three things every app needs before it can start,
# wired so that NO password is ever passed to a container.
#
# THE POINT: MANAGED IDENTITY, NOT CONNECTION STRINGS
# A user-assigned managed identity is created here and handed to every Container App. The app pulls
# its image from ACR, reads its secrets from Key Vault, and connects to Postgres AS that identity —
# Azure AD issues short-lived tokens, and there is no long-lived credential in an env var to leak.
# This is the single most load-bearing security decision in the deployment, and it is the difference
# between "we use Key Vault" (theatre, if the vault's own key is in an env var) and actually not
# having a secret to steal.

resource "azurerm_user_assigned_identity" "apps" {
  name                = "${var.name}-id"
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags
}

# ---- Azure Container Registry ---------------------------------------------------------------------

resource "azurerm_container_registry" "this" {
  name                = "${var.prefix}acr${var.suffix}" # globally unique, alphanumeric only
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = "Basic"
  admin_enabled       = false # admin user is a shared password; the apps pull via managed identity
  tags                = var.tags
}

# The identity may PULL images. AcrPull, not AcrPush — the apps run images, they do not build them.
resource "azurerm_role_assignment" "acr_pull" {
  scope                = azurerm_container_registry.this.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.apps.principal_id
}

# ---- Key Vault ------------------------------------------------------------------------------------

data "azurerm_client_config" "current" {}

resource "azurerm_key_vault" "this" {
  name                = "${var.prefix}-kv-${var.suffix}"
  resource_group_name = var.resource_group_name
  location            = var.location
  tenant_id           = data.azurerm_client_config.current.tenant_id
  sku_name            = "standard"

  # RBAC, not access policies — the modern model, and it lets the managed identity above be granted a
  # role instead of an entry in a per-vault ACL that nothing else can see.
  rbac_authorization_enabled = true
  purge_protection_enabled   = false # a demo vault must be fully destroyable
  tags                       = var.tags
}

# The apps' identity may READ secrets. The operator running terraform may MANAGE them.
resource "azurerm_role_assignment" "kv_apps_read" {
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.apps.principal_id
}

resource "azurerm_role_assignment" "kv_operator_admin" {
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}
