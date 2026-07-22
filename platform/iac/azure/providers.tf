# azurerm 4.x requires the subscription explicitly — no more implicit "whatever az is logged into",
# which is a good thing: it makes the target of a `destroy` unambiguous, and a demo that spends real
# money should never be vague about which subscription it is spending.
provider "azurerm" {
  subscription_id = var.subscription_id

  features {
    # A demo tears down. Let `terraform destroy` empty and remove the Key Vault instead of leaving a
    # soft-deleted shell that blocks the next apply from reusing the name.
    key_vault {
      purge_soft_delete_on_destroy    = true
      recover_soft_deleted_key_vaults = true
    }
    resource_group {
      # Refuse to delete a resource group that still has resources Terraform did not create — a
      # guardrail against a `destroy` quietly taking something that was not part of this demo.
      prevent_deletion_if_contains_resources = true
    }
  }
}
