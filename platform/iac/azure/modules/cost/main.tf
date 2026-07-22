# The tripwire. A deploy-measure-destroy demo on a $200 free credit fails in exactly one way: you
# forget to destroy, and a burstable server and a Redis cache bill quietly for three weeks. This
# budget cannot STOP spend — Azure budgets are alert-only — but it makes forgetting loud.
#
# Scoped to the resource group, so it measures THIS demo and not the whole subscription. Alerts at
# 50/80/100% of actual, and a forecast alert at 100% that fires when Azure PROJECTS the month will
# exceed the cap — the forecast is the one that catches a runaway before it has already spent.

resource "azurerm_consumption_budget_resource_group" "this" {
  name              = "${var.name}-budget"
  resource_group_id = var.resource_group_id

  amount     = var.amount_usd
  time_grain = "Monthly"

  time_period {
    # Budgets require a start date at the first of a month, at midnight UTC.
    start_date = formatdate("YYYY-MM-01'T'00:00:00'Z'", timestamp())
  }

  # Actual-spend alerts: money already gone.
  dynamic "notification" {
    for_each = toset([50, 80, 100])
    content {
      enabled        = true
      threshold      = notification.value
      operator       = "GreaterThanOrEqualTo"
      threshold_type = "Actual"
      contact_emails = var.alert_emails
    }
  }

  # Forecast alert: money Azure predicts you are ABOUT to spend. The early-warning one.
  notification {
    enabled        = true
    threshold      = 100
    operator       = "GreaterThanOrEqualTo"
    threshold_type = "Forecasted"
    contact_emails = var.alert_emails
  }

  lifecycle {
    # timestamp() changes every plan; without this the budget would show a perpetual diff on start_date.
    ignore_changes = [time_period]
  }
}
