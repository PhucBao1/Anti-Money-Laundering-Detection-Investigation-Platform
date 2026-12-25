import type { Assistant, CaseDetail, Report } from "@fincrime/api-client";
import { Card, Facts, linkClass, Notice } from "@fincrime/ui";
import Link from "next/link";
import type { ReactNode } from "react";

import { startAssistant } from "@/app/actions";
import { Account } from "@/components/account";
import { isBusy, State } from "@/components/assistant";
import { ReportForm } from "@/components/report-form";
import { StepForm } from "@/components/step-form";
import { WaitForAssistant } from "@/components/wait-for-assistant";
import { dateTime, day, money, number } from "@/lib/format";
import { CRIMES, clauseText, CUSTOMER_GAP, DIRECTION } from "@/lib/report";
import { actionText, KIND } from "@/lib/text";

/** The report in the order of Mẫu 01. Parts a person writes are open only to its author. */
export function ReportView({ item, report, assistant, editable }: {
  item: CaseDetail; report: Report; assistant?: Assistant; editable: boolean;
}) {
  const { content, customer, transactions, attachments } = report;
  const run = assistant?.runs.find((other) => other.task === "report");
  return (
    <>
      <Card title="Phần I. Bên báo cáo">
        <Facts rows={[
          ["Ngân hàng", report.reporter.bank],
          ["Người lập", report.signatures.drafter ?? item.assignee ?? "chưa có"],
          ["Người kiểm soát", report.signatures.controller ?? "chưa ký"], ["Người ký", report.signatures.signer ?? "chưa ký"],
          ...(report.previous_case_id ? [["Vụ việc trước", report.previous_case_id] as [string, string]] : []),
        ]} />
      </Card>
      <Card title="Phần II. Khách hàng">
        <Facts rows={[
          ["Tên", customer.name ?? "chưa rõ"], ["Loại khách", (customer.kind && KIND[customer.kind]) ?? "không rõ"],
          ["Mã khách", customer.party_id], ["Số tài khoản", number(customer.accounts.length)],
        ]} />
        <details className="mt-2"><summary className="text-[13px] text-accent">Danh sách tài khoản</summary>
          <ul className="mt-1 columns-2 text-[13px]">{customer.accounts.map((node) => <li key={node}><Account node={node} caseId={item.case_id} /></li>)}</ul>
        </details>
        <div className="mt-3"><Notice tone="warn" title="Hệ thống không có, cần bổ sung từ hồ sơ khách trước khi gửi">
          {customer.missing.map((name) => CUSTOMER_GAP[name] ?? name).join(", ")}.
        </Notice></div>
      </Card>
      <Card title={`Phần III. Bên liên quan (${report.related.length})`} flush>
        <table className="data-table">
          <thead><tr><th>Tài khoản</th><th>Chủ tài khoản</th></tr></thead>
          <tbody>{report.related.map((other) => (
            <tr key={other.account}><td><Account node={other.account} caseId={item.case_id} /></td><td>{other.name ?? "chưa rõ"}</td></tr>
          ))}</tbody>
        </table>
      </Card>
      <Card title="Phần IV.2. Giao dịch" flush aside={transactions.first ? `${transactions.count} giao dịch, ${dateTime(transactions.first)} đến ${dateTime(transactions.last!)}` : null}>
        <table className="data-table">
          <thead><tr><th>Chiều</th><th>Đối tác</th><th className="num">Số lần</th><th className="num">Tổng tiền</th></tr></thead>
          <tbody>
            {transactions.flows.map((row, i) => (
              <tr key={i}>
                <td>{DIRECTION[row.direction]}</td>
                <td>{row.accounts.map((node, j) => <span key={node}>{j ? " → " : ""}<Account node={node} caseId={item.case_id} /></span>)}</td>
                <td className="num">{number(row.count)}</td><td className="num">{money(row.amount, row.currency)}</td>
              </tr>
            ))}
            {transactions.totals.map((row) => (
              <tr key={row.direction + row.currency}><td colSpan={3}><b>Tổng {DIRECTION[row.direction]!.toLowerCase()}</b></td><td className="num"><b>{money(row.amount, row.currency)}</b></td></tr>
            ))}
          </tbody>
        </table>
      </Card>

      {editable ? (
        <Card id="report-text" title="Phần IV. Nội dung bạn viết">
          <WaitForAssistant caseId={item.case_id} busy={!!run && isBusy(run)} />
          {run ? <State caseId={item.case_id} run={run} canStop waiting="AI đang viết nháp mục IV.3 và IV.4…" /> : null}
          {assistant?.enabled && !(run && isBusy(run)) ? (
            <div className="mb-3"><StepForm action={startAssistant.bind(null, item.case_id, "draft")} submit={run?.report ? "Nhờ AI viết nháp khác" : "Nhờ AI viết nháp"} pendingText="Đang gửi…" tone="secondary" /></div>
          ) : null}
          <ReportForm key={report.revision} caseId={item.case_id} report={report} draft={run?.report ?? undefined} />
        </Card>
      ) : (
        <Card id="report-text" title="Phần IV. Nội dung">
          <Section title="IV.1. Dấu hiệu theo luật">{content.clauses.length ? content.clauses.map(clauseText).join("; ") : "chưa chọn"}</Section>
          <Section title="IV.2. Giao dịch đã xong chưa">{content.completed == null ? "chưa ghi" : content.completed ? "Đã xong" : "Chưa xong hết"}</Section>
          <Section title="IV.3. Mô tả sự việc">{content.description || item.report_summary || "chưa viết"}</Section>
          <Section title="IV.4. Cơ sở nghi ngờ">{content.grounds || "chưa viết"}</Section>
          <Section title="IV.5. Loại tội phạm có thể liên quan">{content.crimes.length ? content.crimes.join(", ") : CRIMES.at(-1)}</Section>
        </Card>
      )}

      <Card title="Phần IV.6 và V. Phát hiện và xử lý">
        <p className="mb-2">Hệ thống phát hiện lúc {dateTime(report.detected_at)}.</p>
        <ul className="space-y-1 text-[13px]">{report.done.map((step, i) => (
          <li key={i}><span className="text-muted">{dateTime(step.at)}</span> {actionText(step.action)}{step.actor === "system" ? "" : `, ${step.actor}`}</li>
        ))}</ul>
      </Card>
      <Card title="Phần VI. Tài liệu kèm theo">
        <ul className="list-disc space-y-1 pl-4">
          <li><Link className={`${linkClass} underline`} href={`/cases/${item.case_id}#flow`}>Sơ đồ dòng tiền</Link></li>
          <li>
            Sao kê: {attachments.statement.first ? `có từ ${day(attachments.statement.first)} đến ${day(attachments.statement.last!)}` : "chưa tra được"}.
            {attachments.statement.covers_six_months ? "" : " Mẫu yêu cầu ít nhất sáu tháng, cần bổ sung."}
          </li>
          <li>Hồ sơ mở tài khoản: hệ thống không giữ, cần đính kèm từ hồ sơ khách.</li>
        </ul>
      </Card>
    </>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className="mb-3"><h3 className="text-[13px] font-medium text-muted">{title}</h3><p className="whitespace-pre-wrap">{children}</p></section>;
}
