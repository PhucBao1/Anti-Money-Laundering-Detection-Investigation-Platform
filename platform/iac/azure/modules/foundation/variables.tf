variable "name" {
  type        = string
  description = "Name stem (prefix-environment)."
}

variable "location" {
  type        = string
  description = "Azure region."
}

variable "tags" {
  type        = map(string)
  description = "Common tags applied to every resource."
}
