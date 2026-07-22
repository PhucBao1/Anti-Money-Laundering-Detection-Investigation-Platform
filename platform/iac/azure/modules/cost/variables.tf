variable "name" {
  type        = string
  description = "Name stem."
}

variable "resource_group_id" {
  type        = string
  description = "Resource group the budget is scoped to."
}

variable "amount_usd" {
  type        = number
  description = "Monthly budget cap in USD."
}

variable "alert_emails" {
  type        = list(string)
  description = "Emails to notify on threshold breach. Empty is allowed."
}
