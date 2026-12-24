variable "name" {
  type = string
}

variable "resource_group_name" {
  type = string
}

variable "location" {
  type = string
}

variable "tags" {
  type = map(string)
}

variable "log_analytics_workspace_id" {
  type = string
}

variable "identity_id" {
  type        = string
  description = "User-assigned managed identity every app runs as (ACR pull, Key Vault read, DB auth)."
}

variable "acr_login_server" {
  type = string
}

variable "image_tag" {
  type = string
}

variable "secret_ids" {
  type        = map(string)
  description = "Key Vault secret ids the apps mount by reference: redis-key, kafka-connection, cases-dsn."
}

variable "redis_hostname" {
  type = string
}

variable "redis_ssl_port" {
  type = number
}

variable "kafka_bootstrap" {
  type = string
}

variable "app_insights_connection_string" {
  type      = string
  sensitive = true
}

variable "deploy_llm" {
  type = bool
}

variable "deploy_llm_gpu" {
  type        = bool
  description = "Deploy vLLM on the serverless GPU workload profile for chat generation. False falls back to the CPU embed app's Ollama (qwen2.5:3b) — see LLM_BASE_URL logic on case-manager. Kept separate from deploy_llm because the GPU workload profile has a currently-open provider bug (hashicorp/terraform-provider-azurerm#31763) this toggle exists to route around without losing the LLM tier entirely."
}

variable "lake_storage_account_id" {
  type        = string
  description = "The lakehouse storage account — the GNN embeddings hand-off file share lives on it."
}

variable "lake_storage_account_name" {
  type = string
}

variable "lake_storage_account_key" {
  type      = string
  sensitive = true
}

variable "oidc_issuer" {
  type        = string
  description = "Issuer URL of the Keycloak realm whose access tokens the case API accepts."
}
