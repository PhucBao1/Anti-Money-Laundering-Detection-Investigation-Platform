output "postgres_fqdn" {
  value = azurerm_postgresql_flexible_server.this.fqdn
}

output "postgres_database" {
  value = azurerm_postgresql_flexible_server_database.cases.name
}

output "redis_hostname" {
  value = azurerm_managed_redis.this.hostname
}

output "redis_ssl_port" {
  value = azurerm_managed_redis.this.default_database[0].port
}

output "redis_primary_key" {
  value     = azurerm_managed_redis.this.default_database[0].primary_access_key
  sensitive = true
}

output "lake_account_id" {
  value = azurerm_storage_account.lake.id
}

output "lake_account_name" {
  value = azurerm_storage_account.lake.name
}

output "lake_account_key" {
  value     = azurerm_storage_account.lake.primary_access_key
  sensitive = true
}

output "lake_warehouse_url" {
  value = "abfss://${azurerm_storage_container.warehouse.name}@${azurerm_storage_account.lake.name}.dfs.core.windows.net/"
}
