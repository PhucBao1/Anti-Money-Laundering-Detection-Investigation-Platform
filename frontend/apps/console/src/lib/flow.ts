/**
 * Lays transfers out as a chart: a row per account, grouped by bank, and a column per transfer in
 * time order. Positions depend only on the data, so the same case always looks the same.
 */
import { canonicalAccount } from "./format";

export interface FlowTransfer {
  id: string;
  from: string;
  to: string;
  at: string;
  amount: number;
  currency: string | null;
  /** Part of an alert, or of a ring behind one. */
  flagged: boolean;
}

export interface FlowRow {
  id: string;
  bank: string | null;
  /** One account, or everything folded into this row. */
  accounts: string[];
  folded: boolean;
  flagged: boolean;
}

export interface FlowArrow {
  key: string;
  from: number;
  to: number;
  at: string;
  until: string;
  count: number;
  totals: Record<string, number>;
  flagged: boolean;
  transfers: string[];
}

export interface FlowLayout {
  rows: FlowRow[];
  arrows: FlowArrow[];
  /** Transfers between accounts of the same folded row, which have no arrow. */
  hidden: number;
}

/** Above this many accounts, those outside the alert are folded. */
export const MAX_ROWS = 15;
const DAY_MS = 86_400_000;
export const OTHER_BANKS = "other-banks";

export function bankOf(account: string): string {
  return account.split("_")[0] ?? "";
}

export function layoutFlow(input: FlowTransfer[], expanded: ReadonlySet<string> = new Set()): FlowLayout {
  const transfers = input
    .map((t) => ({ ...t, from: canonicalAccount(t.from), to: canonicalAccount(t.to) }))
    .sort((a, b) => a.at.localeCompare(b.at) || a.id.localeCompare(b.id));
  const flagged = new Set(transfers.filter((t) => t.flagged).flatMap((t) => [t.from, t.to]));
  const accounts = [...new Set(transfers.flatMap((t) => [t.from, t.to]))];
  const rows = rowsOf(accounts, flagged, expanded);
  const rowOf = new Map(rows.flatMap((row, index) => row.accounts.map((account) => [account, index] as const)));

  const arrows: FlowArrow[] = [];
  const open = new Map<string, FlowArrow>();
  let hidden = 0;
  for (const t of transfers) {
    const from = rowOf.get(t.from)!;
    const to = rowOf.get(t.to)!;
    const folded = rows[from]!.folded || rows[to]!.folded;
    if (from === to && rows[from]!.folded) {
      hidden += 1;
      continue;
    }
    const key = `${from}>${to}`;
    const current = open.get(key);
    // Transfers of a folded row are added up, for at most 24 hours at a time.
    if (folded && current && Date.parse(t.at) - Date.parse(current.at) < DAY_MS) {
      current.count += 1;
      current.until = t.at;
      current.totals[t.currency ?? ""] = (current.totals[t.currency ?? ""] ?? 0) + t.amount;
      current.transfers.push(t.id);
      continue;
    }
    const arrow: FlowArrow = {
      key: t.id, from, to, at: t.at, until: t.at, count: 1, flagged: t.flagged,
      totals: { [t.currency ?? ""]: t.amount }, transfers: [t.id],
    };
    arrows.push(arrow);
    open.set(key, arrow);
  }
  return { rows, arrows, hidden };
}

function rowsOf(accounts: string[], flagged: Set<string>, expanded: ReadonlySet<string>): FlowRow[] {
  const single = (account: string): FlowRow => ({
    id: account, bank: bankOf(account), accounts: [account], folded: false, flagged: flagged.has(account),
  });
  const banks = [...new Set(accounts.map(bankOf))];
  if (accounts.length <= MAX_ROWS) {
    return banks.flatMap((bank) => accounts.filter((a) => bankOf(a) === bank).map(single));
  }
  const rows: FlowRow[] = [];
  const alone: string[] = [];
  for (const bank of banks) {
    const members = accounts.filter((a) => bankOf(a) === bank);
    const others = members.filter((a) => !flagged.has(a));
    rows.push(...members.filter((a) => flagged.has(a)).map(single));
    if (expanded.has(bank)) rows.push(...others.map(single));
    else if (others.length > 1) rows.push({ id: bank, bank, accounts: others, folded: true, flagged: false });
    else alone.push(...others);
  }
  // Many banks with one account each would not get any shorter by folding per bank.
  if (alone.length > 0) {
    if (expanded.has(OTHER_BANKS) || alone.length === 1) rows.push(...alone.map(single));
    else rows.push({ id: OTHER_BANKS, bank: null, accounts: alone, folded: true, flagged: false });
  }
  return rows;
}
