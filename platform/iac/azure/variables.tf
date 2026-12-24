# Inputs. Every size defaults to the CHEAPEST tier that still produces real numbers — this is a
# deploy-measure-destroy demo, and the point is a p99 latency figure and a throughput figure, not a
# production fleet. Bump the sizes for a load test that needs to push harder; the shape stays.

variable "subscription_id" {
  type        = string
  description = "Azure subscription the demo deploys into. Required by azurerm 4.x, and it is the one thing a destroy must not guess."
}

variable "prefix" {
  type        = string
  default     = "aml"
  description = "Short name stem for every resource. Keep it <= 8 chars — some Azure names (storage, ACR) are tight and globally unique."
  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,7}$", var.prefix))
    error_message = "prefix must be 2-8 lowercase alphanumerics starting with a letter (storage/ACR names are strict)."
  }
}

variable "location" {
  type        = string
  default     = "southeastasia"
  description = "Azure region. southeastasia (Singapore) is the closest low-latency region to Vietnam, which matters for a latency demo run from here."
}

variable "environment" {
  type        = string
  default     = "demo"
  description = "Environment tag. This stack is 'demo' by design — see the readiness verdict in the roadmap."
}

variable "budget_amount_usd" {
  type        = number
  default     = 50
  description = "Monthly budget cap in USD. Alerts fire at 50/80/100%. The whole point of deploy-measure-destroy is to never approach the $200 free credit — this is the tripwire."
}

variable "budget_alert_emails" {
  type        = list(string)
  default     = []
  description = "Where budget alerts go. Empty = no email action (the budget still shows in the portal)."
}

# ---- image references: the services live in ACR, tagged by CI ------------------------------------

variable "image_tag" {
  type        = string
  default     = "latest"
  description = "Container image tag to deploy for every service. A git SHA in CI; 'latest' for a manual demo."
}

variable "deploy_llm" {
  type        = bool
  default     = true
  description = "Deploy the self-hosted LLM tier (embed app always CPU; chat via vLLM/GPU or Ollama/CPU fallback, see deploy_llm_gpu). Off if the metrics run only needs the scoring path."
}

variable "deploy_llm_gpu" {
  type        = bool
  default     = true
  description = "Deploy vLLM on serverless GPU (T4) for chat generation — the source of the vLLM throughput/latency numbers. False falls back to CPU Ollama (qwen2.5:3b) on the embed app, at Ollama-CPU latency, no vLLM metrics. Try true first; the GPU workload profile has a known provider bug (hashicorp/terraform-provider-azurerm#31763) — flip to false without losing the LLM tier if it blocks the apply."
}

variable "deploy_grafana" {
  type        = bool
  default     = false
  description = "Deploy Azure Managed Grafana. Off by default: this subscription/region only offers the 'Standard' SKU (~$9/mo base, not the 'Essential' tier docs/azure_deploy_checklist.md costed this at — SkuIsNotSupported on Essential here, found live) — Standard alone ran up ~$6 in under a day. Flip on only for the session where you're actually capturing dashboard screenshots, then destroy it again."
}

# ---- sizes: cheapest-that-measures ---------------------------------------------------------------

variable "postgres_sku" {
  type        = string
  default     = "B_Standard_B1ms"
  description = "Postgres Flexible SKU. Burstable B1ms is ~$12/mo and holds cases + the 634-chunk RAG corpus fine."
}

variable "eventhubs_capacity" {
  type        = number
  default     = 1
  description = "Event Hubs throughput units (Standard). 1 TU = 1MB/s ingress, enough to show a real ingestion throughput number."
}

variable "oidc_issuer" {
  type        = string
  description = "Issuer URL of the Keycloak realm, e.g. https://id.example.com/realms/fincrime. Keycloak is not deployed by this stack."
}
