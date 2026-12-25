import type { CaseSummary } from "@fincrime/api-client";
import { Badge, linkClass } from "@fincrime/ui";
import Link from "next/link";

import { dateTime, hoursLeft, moneyList, timeLeft } from "@/lib/format";
import { DUE_REASON, reasonLines, STATUS } from "@/lib/text";

const FINISHED = ["filed", "closed"];

export function Deadline({ at, reason, status }: { at: string; reason: string; status: CaseSummary["status"] }) {
  if (FINISHED.includes(status)) return <span className="text-muted">Đã xong</span>;
  const text = timeLeft(at);
  const hours = hoursLeft(at);
  const tone = hours < 0 ? "crit" : hours < 24 ? "warn" : "neutral";
  return <Badge tone={tone} title={`Hạn ${dateTime(at)}: ${DUE_REASON[reason] ?? reason}`}>{text}</Badge>;
}

export function CaseTable({ cases }: { cases: CaseSummary[] }) {
  return (
    <table className="data-table">
      <thead>
        <tr><th>Hạn</th><th>Khách</th><th>Vì sao có ở đây</th><th className="num">Tiền bị cảnh báo</th><th>Trạng thái</th></tr>
      </thead>
      <tbody>
        {cases.map((item) => {
          const reasons = reasonLines(item.reasons);
          return (
            <tr key={item.case_id}>
              <td><Deadline at={item.due_at} reason={item.due_reason} status={item.status} /></td>
              <td>
                <Link href={`/cases/${item.case_id}`} className={`${linkClass} font-medium`} data-evidence>
                  {item.party_name ?? "Khách chưa rõ tên"}
                </Link>
                <span className="block text-xs text-muted">
                  {item.alerts} cảnh báo{item.previous_case_id ? " · có vụ việc cũ" : ""}
                </span>
              </td>
              <td className="min-w-[280px]">
                {reasons.length ? reasons.slice(0, 2).map((text) => <span key={text} className="block">{text}</span>)
                  : "Không khớp luật nào; xem giao dịch để tự đánh giá"}
                {reasons.length > 2 ? <span className="text-xs text-muted">và {reasons.length - 2} lý do khác</span> : null}
              </td>
              <td className="num">{moneyList(item.amounts)}</td>
              <td>
                <Badge tone={STATUS[item.status].tone}>{STATUS[item.status].label}</Badge>
                {item.assignee ? <span className="block text-xs text-muted">{item.assignee}</span> : null}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
