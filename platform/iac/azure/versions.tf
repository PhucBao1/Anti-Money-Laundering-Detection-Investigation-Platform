# Pinned so a `terraform apply` six months from now builds the same thing it builds today. A demo
# that cannot be reproduced is a screenshot, not infrastructure.
terraform {
  required_version = ">= 1.9"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # State is LOCAL by default — this is a deploy-measure-destroy demo, and a local state file that
  # `terraform destroy` reads and then deletes is the simplest thing that is correct. For a team or
  # a long-lived environment, switch to the azurerm backend below (see README) — remote state with
  # locking is the real answer, and the demo should not pretend the local file is one.
  #
  # backend "azurerm" {
  #   resource_group_name  = "tfstate-rg"
  #   storage_account_name = "amltfstate"
  #   container_name       = "tfstate"
  #   key                  = "aml-platform.tfstate"
  # }
}
