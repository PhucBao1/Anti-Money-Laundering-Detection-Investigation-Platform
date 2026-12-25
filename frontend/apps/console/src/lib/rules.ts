import type { Bodies, RuleSet, RulesSummary } from "@fincrime/api-client";
import type { Tone } from "@fincrime/ui";

import { number } from "./format";

export const RULE_NAME: Record<string, string> = {
  SCATTER_10: "Chuyển cho rất nhiều người", SCATTER_5: "Chuyển cho nhiều người", GATHER_10: "Nhận từ nhiều người",
  LAYERING_CROSS_BANK: "Chuyển dồn dập sang ngân hàng khác", BURST_COUNT: "Chuyển nhiều lần",
  BURST_VOLUME: "Chuyển tổng số tiền lớn", NEW_ACCOUNT_LARGE: "Tài khoản mới chuyển khoản lớn",
  SELF_LOOP_FX: "Tự chuyển cho mình và đổi loại tiền",
};

export const FIELD_LABEL: Record<string, string> = {
  distinct_receivers_1h: "Số người nhận trong 1 giờ", distinct_senders_1h: "Số người gửi trong 1 giờ",
  tx_count_1h: "Số lần chuyển trong 1 giờ", cross_bank_ratio_1h: "Tỷ lệ sang ngân hàng khác (0 đến 1)",
  total_amount_1h: "Tổng tiền trong 1 giờ", amount_paid: "Số tiền giao dịch", src_outdeg: "Số lần từng chuyển đi",
};

export const COMPARE: Record<string, string> = { ">=": "từ", ">": "hơn", "==": "bằng" };

export const RULES_STATUS: Record<RulesSummary["status"], { label: string; tone: Tone }> = {
  draft: { label: "Nháp", tone: "neutral" }, simulated: { label: "Đã chạy thử", tone: "accent" },
  pending: { label: "Chờ duyệt", tone: "warn" }, active: { label: "Đang bật", tone: "ok" },
  retired: { label: "Đã tắt", tone: "neutral" }, discarded: { label: "Đã bỏ", tone: "neutral" },
};

export const TYPOLOGY: Record<string, string> = {
  BIPARTITE: "Nhóm gửi sang nhóm nhận", CYCLE: "Vòng tiền", "FAN-IN": "Nhiều về một", "FAN-OUT": "Một ra nhiều",
  "GATHER-SCATTER": "Gom rồi rải", RANDOM: "Không theo mẫu", "SCATTER-GATHER": "Rải rồi gom", STACK: "Nhiều tầng",
};

/** What differs from the version it is based on, in words. */
export function changes(base: RuleSet, rules: RuleSet): string[] {
  const list: string[] = [];
  const say = (what: string, from: number, to: number) => {
    if (from !== to) list.push(`${what}: ${number(from)} → ${number(to)}`);
  };
  say("Điểm cần xem", base.alert_at, rules.alert_at);
  for (const rule of rules.rules) {
    const before = base.rules.find((other) => other.rule_id === rule.rule_id);
    const name = RULE_NAME[rule.rule_id] ?? rule.rule_id;
    if (!before) continue;
    if (before.enabled !== rule.enabled) list.push(`${name}: ${rule.enabled ? "bật" : "tắt"}`);
    say(`${name}, điểm`, before.weight, rule.weight);
    rule.conditions.forEach((condition, i) => {
      say(`${name}, ${(FIELD_LABEL[condition.field] ?? condition.field).toLowerCase()}`, before.conditions[i]!.value, condition.value);
    });
  }
  return list;
}

/** Reads the form back. Every number on it is sent, relative to the base version. */
export function editsFrom(form: FormData, rules: RuleSet): Bodies["Edits"] {
  const value = (name: string) => Number(String(form.get(name) ?? "").replace(",", "."));
  return {
    alert_at: value("alert_at"),
    rules: Object.fromEntries(rules.rules.map((rule) => [rule.rule_id, {
      enabled: form.get(`${rule.rule_id}.enabled`) === "on",
      weight: value(`${rule.rule_id}.weight`),
      thresholds: Object.fromEntries(rule.conditions.filter((c) => c.threshold)
        .map((c) => [c.field, value(`${rule.rule_id}.${c.field}`)])),
    }])),
  };
}
