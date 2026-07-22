locals {
  # One name stem, one tag set, applied everywhere. A destroy that misses a resource is a resource
  # that keeps billing; consistent naming and tags are how you find the stragglers.
  name = "${var.prefix}-${var.environment}"

  tags = {
    project     = "aml-fraud-platform"
    environment = var.environment
    managed_by  = "terraform"
    purpose     = "deploy-measure-destroy"
    cost_center = "portfolio-demo"
  }

  # A short random suffix for the globally-unique names (storage, ACR, Key Vault). Without it, a
  # second person applying this in a second subscription collides on the global namespace.
  suffix = random_string.suffix.result
}

resource "random_string" "suffix" {
  length  = 5
  lower   = true
  upper   = false
  numeric = true
  special = false
}
