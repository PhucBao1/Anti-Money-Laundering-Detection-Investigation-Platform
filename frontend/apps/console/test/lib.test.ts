import type { Evidence, RuleSet } from "@fincrime/api-client";
import { describe, expect, it } from "vitest";

import { evidenceTransfers } from "../src/lib/evidence";
import { layoutFlow, MAX_ROWS, OTHER_BANKS, type FlowTransfer } from "../src/lib/flow";
import { fromLocalInput, maskAccount, money, timeLeft, toLocalInput } from "../src/lib/format";
import { changes, editsFrom } from "../src/lib/rules";
import { problemText, reasonLines, reasonText } from "../src/lib/text";

const transfer = (id: number, from: string, to: string, hour = id, flagged = false): FlowTransfer => ({
  id: `t${id}`, from, to, at: new Date(Date.UTC(2022, 8, 1, hour)).toISOString(), amount: 100, currency: "Euro", flagged,
});

describe("money flow layout", () => {
  it("puts accounts of one bank next to each other and transfers in time order", () => {
    const { rows, arrows } = layoutFlow([transfer(2, "2_B", "1_C"), transfer(1, "1_A", "2_B")]);
    expect(rows.map((r) => r.id)).toEqual(["1_A", "1_C", "2_B"]);
    expect(arrows.map((a) => [rows[a.from]!.id, rows[a.to]!.id])).toEqual([["1_A", "2_B"], ["2_B", "1_C"]]);
  });

  it("treats 020 and 20 as the same bank", () => {
    expect(layoutFlow([transfer(1, "020_A", "3_B"), transfer(2, "3_B", "20_A")]).rows).toHaveLength(2);
  });

  const busy = [
    transfer(0, "9_X", "9_Y", 0, true),
    ...Array.from({ length: 20 }, (_, i) => transfer(i + 1, "9_X", `5_${i}`, 1)),
    ...Array.from({ length: 5 }, (_, i) => transfer(i + 30, `${100 + i}_Z`, "9_X", 2)),
  ];

  it("folds the crowd but never an account in an alert", () => {
    const { rows, arrows } = layoutFlow(busy);
    expect(rows.length).toBeLessThanOrEqual(MAX_ROWS);
    expect(rows.filter((r) => !r.folded).map((r) => r.id)).toEqual(["9_X", "9_Y"]);
    expect(rows.filter((r) => r.folded).map((r) => [r.id, r.accounts.length])).toEqual([["5", 20], [OTHER_BANKS, 5]]);
    expect(arrows.map((a) => a.count).sort((a, b) => a - b)).toEqual([1, 5, 20]);
  });

  it("loses no transfer and no money when folding or opening", () => {
    for (const expanded of [new Set<string>(), new Set(["5"]), new Set(["5", OTHER_BANKS])]) {
      const { arrows, hidden } = layoutFlow(busy, expanded);
      expect(arrows.reduce((n, a) => n + a.count, hidden)).toBe(busy.length);
      expect(arrows.reduce((n, a) => n + a.totals.Euro!, 0)).toBe(busy.length * 100);
    }
  });
});

it("lists a ring's transfers once even when the scorer flagged one of them too", () => {
  const base = { sender_node: "2_B", receiver_node: "1_A", rule_hits: [], feature_snapshot: {}, missing_features: [] };
  const evidence = [
    { ...base, alert_id: "ring", source: "ring_scan", transaction_id: "t2", event_time: "2022-09-02T00:00:00Z", amount_paid: 9, pay_currency: "Euro",
      ring: { accounts: ["1_A", "2_B", "1_A"], amounts: [10, 9], hops: 2, opened: "2022-09-01T00:00:00Z", days: 1, closing_hop: "", transfers: ["t1", "t2"], times: ["2022-09-01T00:00:00Z", "2022-09-02T00:00:00Z"], currencies: ["Euro", "Euro"] } },
    { ...base, alert_id: "scored", source: "scoring", transaction_id: "t2", event_time: "2022-09-02T00:00:00Z", amount_paid: 9, pay_currency: "Euro", payment_format: "wire", ring: null },
  ] as unknown as Evidence[];
  const found = evidenceTransfers(evidence);
  expect(found.map((t) => [t.id, t.alerts])).toEqual([["t1", ["ring"]], ["t2", ["ring", "scored"]]]);
  expect(found[1]!.method).toBe("wire");
});

describe("text", () => {
  it("never shows the whole account number", () => {
    expect(maskAccount("0019337_80D637EE0")).toBe("19337 ••••7EE0");
  });
  it("writes a reason from the evidence, and keeps the service's words for an unknown rule", () => {
    expect(reasonText({ rule_id: "SCATTER_10", description: "", evidence: { distinct_receivers_1h: 47 } })).toContain("47 tài khoản");
    expect(reasonText({ rule_id: "NEW", description: "as is", evidence: {} })).toBe("as is");
  });
  it("collapses the same rule across alerts", () => {
    const hit = (n: number) => ({ rule_id: "SCATTER_10", typology: "", description: "", evidence: { distinct_receivers_1h: n } });
    expect(reasonLines([hit(12), hit(12)])).toHaveLength(1);
    expect(reasonLines([hit(12), hit(30)])[0]).toContain("1 lần tương tự");
  });
  it("names the words a branch must not read", () => {
    expect(problemText({ code: "reveals_case", words: ["rua tien"] })).toContain("rua tien");
  });
  it("writes money, deadlines and Vietnamese time", () => {
    expect(money(1840000.5, "Euro")).toBe("1.840.000,5 EUR");
    const now = Date.parse("2026-12-25T00:00:00Z");
    expect(timeLeft("2026-12-25T05:00:00Z", now)).toBe("Còn 5 giờ");
    expect(timeLeft("2026-12-24T23:30:00Z", now)).toBe("Quá hạn 30 phút");
    expect(Date.parse(fromLocalInput(toLocalInput("2026-12-25T05:00:00Z")))).toBe(Date.parse("2026-12-25T05:00:00Z"));
  });
});

it("sends back the numbers on the rules form and says what changed", () => {
  const rules: RuleSet = { alert_at: 0.8, rules: [{ rule_id: "NEW_ACCOUNT_LARGE", typology: "STRUCTURING", weight: 0.2, enabled: true, description: "",
    conditions: [{ field: "src_outdeg", compare: "==", value: 0 }, { field: "amount_paid", compare: ">", value: 100000, threshold: "threshold" }] }] };
  const form = new FormData();
  for (const [name, value] of [["alert_at", "0.5"], ["NEW_ACCOUNT_LARGE.weight", "0.2"], ["NEW_ACCOUNT_LARGE.amount_paid", "50000"]]) form.set(name!, value!);
  expect(editsFrom(form, rules)).toEqual({ alert_at: 0.5, rules: { NEW_ACCOUNT_LARGE: { enabled: false, weight: 0.2, thresholds: { amount_paid: 50000 } } } });

  const next = structuredClone(rules);
  next.rules[0]!.enabled = false;
  next.rules[0]!.conditions[1]!.value = 50000;
  expect(changes(rules, next)).toEqual([
    "Tài khoản mới chuyển khoản lớn: tắt", "Tài khoản mới chuyển khoản lớn, số tiền giao dịch: 100.000 → 50.000"]);
});
