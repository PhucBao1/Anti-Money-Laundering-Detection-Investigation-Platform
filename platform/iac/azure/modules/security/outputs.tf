output "identity_id" {
  value       = azurerm_user_assigned_identity.apps.id
  description = "User-assigned managed identity the Container Apps run as."
}

output "identity_client_id" {
  value       = azurerm_user_assigned_identity.apps.client_id
  description = "Client id the apps use for AAD token auth to Postgres/Key Vault."
}

output "identity_principal_id" {
  value = azurerm_user_assigned_identity.apps.principal_id
}

output "acr_login_server" {
  value = azurerm_container_registry.this.login_server
}

output "acr_id" {
  value = azurerm_container_registry.this.id
}

output "key_vault_id" {
  value = azurerm_key_vault.this.id
}

output "key_vault_uri" {
  value = azurerm_key_vault.this.vault_uri
}
