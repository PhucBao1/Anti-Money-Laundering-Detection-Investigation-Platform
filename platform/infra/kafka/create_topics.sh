#!/bin/bash
# Create every topic the platform uses, before anything tries to read one.
#
# The Flink job failed on its first submission with
#     Failed to get metadata for topics [fraud.decisions.audit]
# because the scoring API had never published to it. Auto-creation would have hidden
# that, and would have given the topic the broker's defaults — one partition, delete
# retention — which is wrong for `fraud.account.state`.
set -euo pipefail

BROKER="${KAFKA_BROKER:-broker:29092}"

until kafka-topics --bootstrap-server "$BROKER" --list >/dev/null 2>&1; do
  echo "waiting for $BROKER ..."
  sleep 2
done

create() {
  local topic="$1"; shift
  kafka-topics --bootstrap-server "$BROKER" --create --if-not-exists \
    --topic "$topic" --partitions "${PARTITIONS:-3}" --replication-factor 1 "$@" \
    >/dev/null 2>&1 || true
  echo "  $topic"
}

echo "creating topics on $BROKER"

# The raw stream. Retention matters more than it looks: if Flink loses its state and
# the topic has aged out, the account totals cannot be recomputed from Kafka alone —
# they have to be replayed out of Iceberg (pipelines/jobs/replay_from_silver.py).
create transactions.raw --config retention.ms=1209600000   # 14 days

# Windowed features and alerts: consumed within minutes, no reason to keep them long.
create fraud.velocity.features
create fraud.fanin.features
create fraud.alerts.velocity

# The scoring API's audit trail. Flink lands it in Iceberg; keep a fortnight on the
# topic so a materializer outage does not lose compliance records.
create fraud.decisions.audit --config retention.ms=1209600000

# Audit events that could not become a case. A person has to look, so keep them for 90 days.
create fraud.decisions.audit.dlq --config retention.ms=7776000000

# Running per-account totals. COMPACTED, not retained by time: each record is the
# latest snapshot for one account, not an event. A rebuilt materializer must replay
# one record per account, not one per transaction — and a time-based retention would
# silently delete the state of any account that went quiet.
create fraud.account.state --config cleanup.policy=compact \
                           --config min.cleanable.dirty.ratio=0.1

echo "done"
