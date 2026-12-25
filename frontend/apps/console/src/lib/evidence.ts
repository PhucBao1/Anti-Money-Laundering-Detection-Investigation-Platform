import type { Evidence, Transfer } from "@fincrime/api-client";

import type { FlowTransfer } from "./flow";

export interface EvidenceTransfer extends FlowTransfer {
  /** Alerts this transfer belongs to. */
  alerts: string[];
  method: string | null;
}

/** Every transfer the case's alerts rest on, once each, oldest first. */
export function evidenceTransfers(evidence: Evidence[]): EvidenceTransfer[] {
  const found = new Map<string, EvidenceTransfer>();
  const add = (transfer: Omit<EvidenceTransfer, "alerts" | "flagged">, alert: string) => {
    const known = found.get(transfer.id);
    if (!known) found.set(transfer.id, { ...transfer, flagged: true, alerts: [alert] });
    else {
      if (!known.alerts.includes(alert)) known.alerts.push(alert);
      known.method ??= transfer.method;
    }
  };
  for (const alert of evidence) {
    if (alert.event_time) {
      add({
        id: alert.transaction_id, from: alert.sender_node, to: alert.receiver_node, at: alert.event_time,
        amount: alert.amount_paid ?? 0, currency: alert.pay_currency ?? null, method: alert.payment_format ?? null,
      }, alert.alert_id);
    }
    const ring = alert.ring;
    ring?.transfers?.forEach((id, i) => {
      add({
        id, from: ring.accounts[i]!, to: ring.accounts[i + 1]!, at: ring.times![i]!, amount: ring.amounts[i]!,
        currency: ring.currencies?.[i] ?? null, method: null,
      }, alert.alert_id);
    });
  }
  return [...found.values()].sort((a, b) => a.at.localeCompare(b.at));
}

export function historyTransfers(transfers: Transfer[], flagged: ReadonlySet<string>): FlowTransfer[] {
  return transfers.map((t) => ({
    id: t.transaction_id, from: t.src_node, to: t.dst_node, at: t.event_time, amount: t.amount,
    currency: t.pay_currency ?? null, flagged: flagged.has(t.transaction_id),
  }));
}
