variable "name" {
  type = string
}

variable "suffix" {
  type = string
}

variable "resource_group_name" {
  type = string
}

variable "location" {
  type = string
}

variable "capacity" {
  type        = number
  description = "Event Hubs throughput units (1 TU = 1 MB/s ingress)."
}

variable "tags" {
  type = map(string)
}
