variable "name" {
  type = string
}

variable "resource_group_name" {
  type = string
}

variable "resource_group_id" {
  type        = string
  description = "Scope for the Monitoring Reader role assignment."
}

variable "location" {
  type = string
}

variable "tags" {
  type = map(string)
}
