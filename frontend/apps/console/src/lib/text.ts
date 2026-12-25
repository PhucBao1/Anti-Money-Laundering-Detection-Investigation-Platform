/** Everything the service says in codes, in plain Vietnamese. */
import type { AuditEvent, CaseStatus, CaseSummary, Problem, Reason, RoleName, TimelineEntry } from "@fincrime/api-client";
import type { Tone } from "@fincrime/ui";

import { money, number, percent } from "./format";

export const ROLE: Record<RoleName, string> = {
  investigator: "Điều tra viên",
  controller: "Người kiểm soát",
  legal_representative: "Đại diện pháp luật",
  fraud_analyst: "Nhân viên gian lận",
  kyc_analyst: "Nhân viên hồ sơ khách",
  detection_manager: "Quản lý phát hiện",
  auditor: "Kiểm toán",
};

export const STATUS: Record<CaseStatus, { label: string; tone: Tone; step: number }> = {
  new: { label: "Chưa ai nhận", tone: "neutral", step: 0 },
  in_review: { label: "Đang xem", tone: "accent", step: 1 },
  waiting_info: { label: "Chờ thông tin", tone: "warn", step: 1 },
  drafting: { label: "Đang soạn báo cáo", tone: "accent", step: 3 },
  pending_control: { label: "Chờ kiểm soát", tone: "warn", step: 4 },
  pending_signature: { label: "Chờ ký", tone: "warn", step: 5 },
  ready_to_file: { label: "Đủ chữ ký, chờ gửi", tone: "warn", step: 5 },
  filed: { label: "Đã gửi báo cáo", tone: "ok", step: 6 },
  closed: { label: "Đã đóng", tone: "neutral", step: 6 },
};
export const STEPS = ["Nhận việc", "Kiểm tra", "Kết luận", "Lập báo cáo", "Kiểm soát", "Ký và gửi"];

export const QUEUE: Record<string, { label: string; empty: string }> = {
  unassigned: { label: "Chưa ai nhận", empty: "Mọi vụ việc đều đã có người nhận." },
  mine: { label: "Việc của tôi", empty: "Bạn chưa có vụ việc nào. Bấm “Lấy vụ tiếp theo” để bắt đầu." },
  returned: { label: "Bị trả lại", empty: "Không có báo cáo nào bị trả lại." },
  waiting: { label: "Chờ thông tin", empty: "Bạn không chờ ai trả lời." },
  control: { label: "Chờ kiểm soát", empty: "Không có báo cáo nào chờ bạn kiểm soát." },
  signature: { label: "Chờ ký", empty: "Không có báo cáo nào chờ bạn ký." },
  filing: { label: "Chờ gửi", empty: "Không có báo cáo nào chờ gửi." },
  overdue: { label: "Quá hạn", empty: "Không có vụ việc nào quá hạn." },
  open: { label: "Tất cả đang mở", empty: "Không có vụ việc nào đang mở." },
};

/** Which queues each role gets as tabs. */
export const TABS: Partial<Record<RoleName, string[]>> = {
  investigator: ["mine", "unassigned", "returned", "waiting", "open"],
  controller: ["control", "open"],
  legal_representative: ["signature", "filing", "open"],
  detection_manager: ["unassigned", "overdue", "open"],
  auditor: ["open", "overdue"],
};

export const OUTCOME: Record<NonNullable<CaseSummary["outcome"]>, string> = {
  confirmed_laundering: "Xác nhận rửa tiền",
  false_positive: "Không đáng ngờ",
  inconclusive: "Chưa đủ căn cứ",
  escalated: "Đã gửi báo cáo giao dịch đáng ngờ",
};

export const DUE_REASON: Record<string, string> = {
  transfer: "3 ngày làm việc kể từ giao dịch",
  detection: "1 ngày làm việc kể từ khi hệ thống phát hiện, vì giao dịch đã qua hạn 3 ngày",
  suspicion: "1 ngày làm việc kể từ khi có cơ sở nghi ngờ",
  crime_signs: "24 giờ kể từ khi thấy dấu hiệu tội phạm",
};

export const PAYMENT: Record<string, string> = {
  wire: "Chuyển khoản", ach: "Thanh toán bù trừ", cheque: "Séc", "credit card": "Thẻ tín dụng",
  cash: "Tiền mặt", bitcoin: "Bitcoin", reinvestment: "Tái đầu tư",
};

export const KIND: Record<string, string> = {
  Corporation: "Công ty", Partnership: "Công ty hợp danh", "Sole Proprietorship": "Hộ kinh doanh",
  Individual: "Cá nhân", Country: "Cơ quan nhà nước", Direct: "Khách trực tiếp",
};

function duration(hours: number): string {
  return hours < 48 ? `${number(hours)} giờ` : `${number(Math.round(hours / 2.4) / 10)} ngày`;
}

type Value = (key: string) => number;
const REASONS: Record<string, (value: Value, evidence: Reason["evidence"]) => string> = {
  RING_SCAN: (v, e) =>
    `Tiền quay về tài khoản ban đầu sau ${v("hops")} lần chuyển, qua ${v("banks")} ngân hàng trong ` +
    `${duration(v("hours"))}; gửi đi ${money(v("sent"), String(e.sent_currency ?? ""))}, về ${percent(v("returned"), 0)}`,
  SCATTER_10: (v) => `Chuyển cho ${v("distinct_receivers_1h")} tài khoản khác nhau trong một giờ`,
  SCATTER_5: (v) => `Chuyển cho ${v("distinct_receivers_1h")} tài khoản khác nhau trong một giờ`,
  GATHER_10: (v) => `Nhận tiền từ ${v("distinct_senders_1h")} tài khoản khác nhau trong một giờ`,
  LAYERING_CROSS_BANK: (v) => `${percent(v("cross_bank_ratio_1h"), 0)} giao dịch trong một giờ đi sang ngân hàng khác`,
  BURST_COUNT: (v) => `Chuyển ${v("tx_count_1h")} lần trong một giờ`,
  BURST_VOLUME: (v) => `Chuyển tổng cộng ${number(v("total_amount_1h"))} đơn vị tiền trong một giờ`,
  NEW_ACCOUNT_LARGE: (v) => `Tài khoản chưa từng chuyển tiền đi, lần đầu đã chuyển ${number(v("amount_paid"))}`,
  SELF_LOOP_FX: () => "Tự chuyển cho mình và đổi loại tiền",
};

/** A rule this console does not know yet still says what the service said. */
export function reasonText(reason: Pick<Reason, "rule_id" | "description" | "evidence">): string {
  const evidence = reason.evidence ?? {};
  const write = REASONS[reason.rule_id];
  return write ? write((key) => Number(evidence[key] ?? 0), evidence) : reason.description;
}

/** One line per rule. Alerts of one case often repeat the same rule with other numbers. */
export function reasonLines(reasons: Reason[]): string[] {
  const texts = new Map<string, string[]>();
  for (const reason of reasons) texts.set(reason.rule_id, [...(texts.get(reason.rule_id) ?? []), reasonText(reason)]);
  // Ten receivers already says five.
  if (texts.has("SCATTER_10")) texts.delete("SCATTER_5");
  return [...texts.values()].map((all) => {
    const different = [...new Set(all)];
    return different.length > 1 ? `${different[0]} (và ${different.length - 1} lần tương tự)` : (different[0] ?? "");
  });
}

export const REPORT_PART: Record<string, string> = {
  clauses: "dấu hiệu theo luật (IV.1)", completed: "giao dịch đã xong hay chưa (IV.2)",
  description: "mô tả sự việc (IV.3)", grounds: "cơ sở nghi ngờ (IV.4)",
};

const PROBLEMS: Record<string, string> = {
  stale: "Vụ việc vừa được người khác thay đổi. Tải lại để xem bản mới; phần bạn đang viết vẫn giữ nguyên.",
  wrong_step: "Vụ việc đã sang bước khác nên không làm được việc này nữa.",
  role: "Vai của bạn không được làm việc này.",
  not_yours: "Vụ việc này do người khác xử lý.",
  own_work: "Bạn đã tham gia lập báo cáo này nên không được duyệt nó.",
  not_found: "Không tìm thấy.",
  missing_text: "Bạn chưa điền đủ nội dung bắt buộc.",
  unknown_investigator: "Người này chưa từng đăng nhập hoặc không phải điều tra viên.",
  already_assessed: "Bạn đã ghi nhận định cho vụ này rồi.",
  assess_first: "Hãy ghi nhận định của bạn trước.",
  bad_date: "Ngày giờ không hợp lệ.",
  date_in_the_past: "Thời điểm phải ở tương lai.",
  after_deadline: "Không được hẹn quá hạn của vụ việc.",
  already_answered: "Câu hỏi này đã có trả lời.",
  unavailable: "Hệ thống vụ việc tạm thời không trả lời. Thử lại sau ít phút.",
  no_transfers: "Chưa tra được lịch sử giao dịch. Bạn vẫn kết luận được bằng các giao dịch trong vụ việc.",
  report_incomplete: "Báo cáo còn thiếu phần bắt buộc.",
  assistant_off: "Trợ lý AI đang tắt.",
  assistant_busy: "Trợ lý đang làm việc này rồi. Đợi một chút.",
  own_rules: "Bạn đã tham gia sửa bản luật này nên phải để quản lý khác duyệt.",
  simulate_again: "Bản luật đang bật vừa đổi, nên kết quả chạy thử không còn đúng. Chạy thử lại.",
  no_change: "Bản này giống hệt bản đang bật.",
  bad_rules: "Có ngưỡng không hợp lệ.",
  no_history: "Chưa có dữ liệu để chạy thử. Nhờ quản trị chạy `make rule-history`.",
  sign_in: "Phiên đăng nhập đã hết. Tải lại trang để đăng nhập.",
};

export function problemText(problem: Pick<Problem, "code"> & { words?: string[] }): string {
  if (problem.code === "reveals_case") {
    return `Câu này có thể làm lộ việc điều tra. Bỏ hoặc đổi các từ: ${(problem.words ?? []).join(", ")}.`;
  }
  if (problem.code === "report_incomplete") {
    return `Báo cáo còn thiếu: ${(problem.words ?? []).map((part) => REPORT_PART[part] ?? part).join("; ")}.`;
  }
  return PROBLEMS[problem.code] ?? "Không làm được. Thử lại, nếu vẫn lỗi thì báo quản trị.";
}

const ACTIONS: Record<string, string> = {
  case_opened: "Mở vụ việc", alert_added: "Thêm cảnh báo", claim: "Nhận việc", assign: "Giao việc",
  assess: "Ghi nhận định", conclude: "Kết luận", submit: "Trình báo cáo", approve: "Ký duyệt",
  return: "Trả lại báo cáo", file: "Ghi mã xác nhận đã gửi", snooze: "Tạm hoãn", resume: "Tiếp tục xử lý",
  ask_branch: "Hỏi chi nhánh", record_answer: "Ghi câu trả lời của chi nhánh", ask: "Hỏi trợ lý AI",
  view: "Xem vụ việc", view_evidence: "Xem bằng chứng", view_scores: "Xem điểm", view_timeline: "Xem diễn biến",
  view_audit: "Xem nhật ký", view_party: "Xem khách hàng", view_account: "Xem tài khoản",
  view_graph: "Xem dòng tiền", view_queue: "Xem hàng đợi", reveal_account: "Mở số tài khoản",
  transfer: "Giao dịch bị cảnh báo", rules_draft: "Tạo bản luật nháp", rules_edit: "Sửa luật",
  rules_simulate: "Chạy thử luật", rules_submit: "Gửi duyệt luật", rules_approve: "Duyệt luật",
  rules_return: "Trả lại bản luật", save_report: "Lưu báo cáo", view_report: "Xem báo cáo",
  view_assistant: "Xem phần AI viết", assistant_brief: "Nhờ AI cân nhắc vụ việc", assistant_question: "Hỏi trợ lý AI",
  assistant_report: "Nhờ AI viết nháp báo cáo", assistant_stop: "Dừng trợ lý AI", rules_discard: "Bỏ bản luật nháp",
};

export function actionText(action: string): string {
  return ACTIONS[action] ?? action;
}

const LEANING: Record<string, string> = {
  suspicious: "đáng ngờ", not_suspicious: "không đáng ngờ", unsure: "chưa chắc", inconclusive: "chưa đủ căn cứ",
};

/** The part of an audit or timeline record worth reading. */
export function detailText(entry: Pick<AuditEvent, "detail"> | Pick<TimelineEntry, "detail">): string {
  const detail = entry.detail as Record<string, unknown>;
  const text = (key: string) => (detail[key] == null ? "" : String(detail[key]));
  const status = (key: string) => STATUS[text(key) as CaseStatus]?.label ?? text(key);
  const parts: string[] = [];
  if (detail.leaning || detail.conclusion) parts.push(LEANING[text("leaning") || text("conclusion")] ?? "");
  if (detail.crime_signs === true) parts.push("có dấu hiệu tội phạm");
  if (detail.assignee) parts.push(`giao cho ${text("assignee")}`);
  if (detail.question) parts.push(text("question"));
  if (detail.recipient) parts.push(`gửi ${text("recipient")}`);
  if (detail.reason) parts.push(text("reason"));
  if (detail.confirmation_code) parts.push(`mã ${text("confirmation_code")}`);
  if (detail.from && detail.to && !detail.alert_id) parts.push(`${status("from")} → ${status("to")}`);
  return parts.filter(Boolean).join(" · ");
}
