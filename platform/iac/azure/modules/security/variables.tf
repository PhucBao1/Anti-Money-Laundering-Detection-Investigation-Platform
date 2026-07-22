variable "name" {
  type        = string
  description = "Name stem (prefix-environment)."
}

variable "prefix" {
  type        = string
  description = "Short stem for globally-unique names (ACR, Key Vault)."
}

variable "suffix" {
  type        = string
  description = "Random suffix keeping globally-unique names collision-free."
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
