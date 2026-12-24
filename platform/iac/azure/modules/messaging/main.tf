# Event Hubs, speaking the Kafka protocol — so the ingestion service publishes with the SAME
# confluent-kafka client it uses locally against a real broker, pointed at a different bootstrap
# server. This is where the ingestion THROUGHPUT number comes from: Event Hubs reports incoming
# bytes/sec and messages/sec per hub, and 1 throughput unit is 1 MB/s of ingress to measure against.
#
# WHY EVENT HUBS AND NOT MANAGED KAFKA (HDInsight)
# HDInsight Kafka is a cluster of VMs that bill by the hour whether or not a message flows — the
# opposite of deploy-measure-destroy. Event Hubs is the managed, Kafka-API-compatible service that
# scales by throughput unit and costs cents for a demo's worth of traffic.

resource "azurerm_eventhub_namespace" "this" {
  name                = "${var.name}-evh-${var.suffix}"
  resource_group_name = var.resource_group_name
  location            = var.location

  sku                  = "Standard" # Standard is the tier that exposes the Kafka endpoint
  capacity             = var.capacity
  auto_inflate_enabled = false # keep the throughput fixed so the demo's cost is predictable

  tags = var.tags
}

# The decisions topic the scoring service publishes every decision to, and the case manager consumes.
resource "azurerm_eventhub" "decisions" {
  name              = "fraud.decisions.audit"
  namespace_id      = azurerm_eventhub_namespace.this.id
  partition_count   = 4 # parallelism for the throughput number; consumers scale up to this
  message_retention = 1 # days — a demo does not need a week of replay
}

# Audit events that could not become a case.
resource "azurerm_eventhub" "decisions_dlq" {
  name              = "fraud.decisions.audit.dlq"
  namespace_id      = azurerm_eventhub_namespace.this.id
  partition_count   = 1
  message_retention = 7
}

# The raw ingestion topic.
resource "azurerm_eventhub" "transactions" {
  name              = "transactions.raw"
  namespace_id      = azurerm_eventhub_namespace.this.id
  partition_count   = 4
  message_retention = 1
}

# streaming-engine's outputs — Kafka does not need these declared ahead of time (auto-creation),
# but Event Hubs does not auto-create topics on first produce/consume the way a local broker with
# auto.create.topics.enable does. Discovered live: feature-materializer's consumer subscribed
# before these existed and got UNKNOWN_TOPIC_OR_PART on all three, forever, until they were created.
resource "azurerm_eventhub" "velocity_features" {
  name              = "fraud.velocity.features"
  namespace_id      = azurerm_eventhub_namespace.this.id
  partition_count   = 4
  message_retention = 1
}

resource "azurerm_eventhub" "fanin_features" {
  name              = "fraud.fanin.features"
  namespace_id      = azurerm_eventhub_namespace.this.id
  partition_count   = 4
  message_retention = 1
}

resource "azurerm_eventhub" "account_state" {
  name              = "fraud.account.state"
  namespace_id      = azurerm_eventhub_namespace.this.id
  partition_count   = 4
  message_retention = 1
}

resource "azurerm_eventhub" "velocity_alerts" {
  name              = "fraud.alerts.velocity"
  namespace_id      = azurerm_eventhub_namespace.this.id
  partition_count   = 4
  message_retention = 1
}


resource "azurerm_eventhub" "schemas" {
  name            = "schemas-store" # Event Hub names can't start with "_"; see comment above
  namespace_id    = azurerm_eventhub_namespace.this.id
  partition_count = 1

  retention_description {
    cleanup_policy                    = "Compact"
    tombstone_retention_time_in_hours = 168 # 7 days — how long a deleted-schema marker survives
  }
}

# A send/listen SAS rule at the namespace. The Kafka clients authenticate with this connection string
# (SASL/PLAIN) — Event Hubs' Kafka endpoint does not accept AAD tokens the way the native SDK does,
# so THIS credential goes into Key Vault rather than being replaced by managed identity.
resource "azurerm_eventhub_namespace_authorization_rule" "app" {
  name                = "app"
  namespace_name      = azurerm_eventhub_namespace.this.name
  resource_group_name = var.resource_group_name

  listen = true
  send   = true
  manage = false
}
