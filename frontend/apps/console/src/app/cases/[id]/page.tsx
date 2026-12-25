import type { Assistant, CaseDetail, Evidence } from "@fincrime/api-client";
import { getSession } from "@fincrime/auth";
import { Badge, Card, Empty, Facts, Field, fieldClass, linkClass, Notice } from "@fincrime/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { recordAnswer } from "@/app/actions";
import { Account } from "@/components/account";
import { AssistantCard } from "@/components/assistant";
import { Deadline } from "@/components/case-table";
import { MoneyFlow } from "@/components/money-flow";
import { NextStep } from "@/components/next-step";
import { ReportView } from "@/components/report";
import { StepForm } from "@/components/step-form";
import { TransferTable } from "@/components/transfer-table";
import { api, load } from "@/lib/api";
import { evidenceTransfers, historyTransfers } from "@/lib/evidence";
import { dateTime, moneyList, number, percent } from "@/lib/format";
import { actionText, detailText, KIND, OUTCOME, problemText, reasonText, STATUS, STEPS } from "@/lib/text";

export const metadata: Metadata = { title: "Vụ việc" };

const TABS = { overview: "Tổng quan", transactions: "Giao dịch", customer: "Khách hàng", report: "Báo cáo", branch: "Hỏi chi nhánh", timeline: "Diễn biến", log: "Nhật ký" };
type Tab = keyof typeof TABS;
type Client = Awaited<ReturnType<typeof api>>;

export default async function CasePage({ params, searchParams }: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ tab?: string; alert?: string; tx?: string }>;
}) {
  const { id } = await params;
  const { tab: wanted, alert, tx } = await searchParams;
  const session = await getSession();
  if (!session) redirect("/login");
  const client = await api();
  const path = { params: { path: { case_id: id } } };
  const [detail, evidence] = await Promise.all([
    load(client.GET("/api/v1/cases/{case_id}", path)),
    load(client.GET("/api/v1/cases/{case_id}/evidence", path)),
  ]);
  if (detail.problem?.code === "not_found") notFound();
  if (!detail.data) return <Notice tone="crit" role="alert">{problemText(detail.problem!)}</Notice>;
  const item = detail.data;

  const readsLog = session.roles.some((role) => ["controller", "legal_representative", "auditor"].includes(role)) || item.assignee === session.username;
  const hasReport = ["drafting", "pending_control", "pending_signature", "ready_to_file", "filed"].includes(item.status);
  const tabs = (Object.keys(TABS) as Tab[]).filter((name) => (name !== "log" || readsLog) && (name !== "report" || hasReport));
  const tab = tabs.find((name) => name === wanted) ?? "overview";
  const [report, assistant] = await Promise.all([
    hasReport ? load(client.GET("/api/v1/cases/{case_id}/report", path)) : null,
    item.scores_visible && ["overview", "report"].includes(tab) ? load(client.GET("/api/v1/cases/{case_id}/assistant", path)) : null,
  ]);
  const mine = session.roles.includes("investigator") && item.assignee === session.username;
  const investigators = session.roles.includes("detection_manager")
    ? ((await load(client.GET("/api/v1/staff/investigators"))).data ?? []) : [];

  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-2.5">
        <h1 className="text-xl font-semibold">{item.party_name ?? "Khách chưa rõ tên"}</h1>
        <Badge tone={STATUS[item.status].tone}>{STATUS[item.status].label}</Badge>
        <Deadline at={item.due_at} reason={item.due_reason} status={item.status} />
        {item.origin === "sample" ? <Badge tone="ai">Chọn ngẫu nhiên dưới ngưỡng</Badge> : null}
        <span className="ml-auto text-xs text-muted">{item.case_id}</span>
      </div>
      <Stepper item={item} />
      <div className="grid items-start gap-3.5 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="min-w-0">
          <nav aria-label="Phần của vụ việc" className="mb-3 flex gap-1 overflow-x-auto border-b border-line">
            {tabs.map((name) => (
              <Link key={name} href={`/cases/${id}?tab=${name}`} scroll={false} aria-current={name === tab ? "page" : undefined}
                className="border-b-2 border-transparent px-3 py-2 whitespace-nowrap text-muted hover:text-ink aria-[current=page]:border-accent aria-[current=page]:font-semibold aria-[current=page]:text-ink">
                {TABS[name]}
              </Link>
            ))}
          </nav>
          {tab === "overview" ? <Overview item={item} client={client} evidence={evidence.data} problem={evidence.problem && problemText(evidence.problem)} assistant={assistant?.data} mine={mine}
            canAsk={session.roles.some((role) => ["investigator", "controller", "legal_representative"].includes(role))} /> : null}
          {tab === "transactions" ? <Transactions item={item} client={client} evidence={evidence.data ?? []} alert={alert} tx={tx} /> : null}
          {tab === "report" && report ? (report.data
            ? <ReportView item={item} report={report.data} assistant={assistant?.data} editable={mine && item.status === "drafting"} />
            : <Notice tone="crit" role="alert">{problemText(report.problem)}</Notice>) : null}
          {tab === "customer" ? <Customer item={item} client={client} /> : null}
          {tab === "branch" ? <Branch item={item} mine={item.assignee === session.username} /> : null}
          {tab === "timeline" ? <Timeline id={id} client={client} /> : null}
          {tab === "log" ? <Log id={id} client={client} /> : null}
        </div>
        <aside aria-label="Việc cần làm"><NextStep item={item} session={session} investigators={investigators} report={report?.data} /></aside>
      </div>
    </>
  );
}

function Stepper({ item }: { item: CaseDetail }) {
  const { step } = STATUS[item.status];
  const now = item.status === "in_review" && item.assessed ? 2 : step;
  return (
    <ol aria-label="Các bước của vụ việc" className="mb-3.5 grid grid-cols-3 overflow-hidden rounded-lg border border-line bg-card text-[13px] md:grid-cols-6">
      {STEPS.map((name, i) => {
        // A case closed without a report never went through the last three steps.
        const done = i < now && !(item.status === "closed" && i > 2);
        return (
          <li key={name} aria-current={i === now ? "step" : undefined}
            className="border-r border-line px-3 py-2 text-muted last:border-r-0 aria-[current=step]:bg-accent-soft aria-[current=step]:font-semibold aria-[current=step]:text-accent">
            {done ? <span className="mr-1 text-ok" aria-label="đã xong">✓</span> : <span className="mr-1">{i + 1}.</span>}{name}
          </li>
        );
      })}
    </ol>
  );
}

async function Overview({ item, client, evidence, problem, assistant, canAsk, mine }: {
  item: CaseDetail; client: Client; evidence?: Evidence[]; problem?: string; assistant?: Assistant; canAsk: boolean; mine: boolean;
}) {
  if (!evidence) return <Notice tone="crit" role="alert" title="Chưa đọc được bằng chứng">{problem}</Notice>;
  const transfers = evidenceTransfers(evidence);
  const missing = [...new Set(evidence.flatMap((alert) => alert.missing_features))];
  return (
    <>
      <Card title="Vì sao cần xem" aside={`${evidence.length} cảnh báo · ${moneyList(item.amounts)}`}>
        <ul className="divide-y divide-line">
          {evidence.map((alert) => (
            <li key={alert.alert_id} className="py-2 first:pt-0 last:pb-0">
              {alert.rule_hits.length ? alert.rule_hits.map((hit) => <p key={hit.rule_id}>{reasonText({ ...hit, evidence: hit.evidence ?? {} })}</p>)
                : <p>Không khớp luật nào. Model thấy giao dịch này khác thường.</p>}
              <p className="mt-0.5 text-[13px] text-muted">
                {alert.event_time ? dateTime(alert.event_time) : ""} ·{" "}
                {alert.rules_version ? `luật bản ${alert.rules_version} · ` : ""}
                <Link data-evidence className={`${linkClass} underline`} href={`/cases/${item.case_id}?tab=transactions&alert=${alert.alert_id}`} scroll={false}>
                  xem {alert.ring?.transfers?.length ?? 1} giao dịch
                </Link>
              </p>
            </li>
          ))}
        </ul>
        {missing.length ? <Notice tone="warn" title="Lúc chấm có dữ liệu không đọc được">Con số bằng 0 dưới đây có thể chỉ là thiếu dữ liệu: {missing.join(", ")}.</Notice> : null}
      </Card>
      <Card id="flow" title="Dòng tiền" aside={<Link className={linkClass} href={`/accounts/${evidence[0]?.sender_node}/flow?case=${item.case_id}`}>Mở rộng quanh tài khoản</Link>}>
        <MoneyFlow transfers={transfers} />
        <details className="mt-3">
          <summary className="text-[13px] text-accent">Xem dưới dạng bảng</summary>
          <div className="mt-2"><TransferTable transfers={transfers} caseId={item.case_id} caption="Các giao dịch trong sơ đồ" /></div>
        </details>
      </Card>
      {assistant ? <AssistantCard caseId={item.case_id} assistant={assistant} canAsk={canAsk} canRewrite={mine && item.status !== "filed" && item.status !== "closed"} /> : null}
      {item.scores_visible ? <ScoresCard id={item.case_id} client={client} /> : null}
    </>
  );
}

async function ScoresCard({ id, client }: { id: string; client: Client }) {
  const { data, problem } = await load(client.GET("/api/v1/cases/{case_id}/scores", { params: { path: { case_id: id } } }));
  if (!data) return <Notice tone="warn" title="Chưa đọc được điểm">{problemText(problem)}</Notice>;
  return (
    <Card title="Điểm của hệ thống" flush aside="Điểm là gợi ý xếp thứ tự, không phải kết luận">
      <table className="data-table">
        <thead><tr><th>Cảnh báo</th><th className="num">Rủi ro hơn bao nhiêu giao dịch</th><th className="num">Điểm luật</th><th>Yếu tố đẩy điểm nhiều nhất</th></tr></thead>
        <tbody>
          {data.map((row) => (
            <tr key={row.alert_id}>
              <td>{row.alert_id}</td>
              <td className="num">{row.model_risk == null ? "Model không chấm" : percent(row.model_risk, 2)}</td>
              <td className="num">{row.rule_score == null ? "" : number(row.rule_score)}</td>
              <td>{row.top_features.slice(0, 3).map((f) => f.feature).join(", ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

async function Transactions({ item, client, evidence, alert, tx }: { item: CaseDetail; client: Client; evidence: Evidence[]; alert?: string; tx?: string }) {
  const transfers = evidenceTransfers(evidence);
  const flagged = new Set(transfers.map((t) => t.id));
  // `tx`: the transfers one of the assistant's points rests on. They may be only in the history.
  const picked = new Set(tx?.split(","));
  const marked = new Set(transfers.filter((t) => picked.has(t.id) || (alert && t.alerts.includes(alert))).map((t) => t.id));
  const party = (await load(client.GET("/api/v1/parties/{party_id}", { params: { path: { party_id: item.party_id } } }))).data;
  // The customer's accounts that take part in the case, not every account they own.
  const involved = [...new Set(transfers.flatMap((t) => [t.from, t.to]))]
    .filter((node) => party?.accounts.includes(node.replace(/^0+(?=\d)/, ""))).slice(0, 3);
  const histories = await Promise.all(involved.map(async (node) => ({
    node, ...(await load(client.GET("/api/v1/accounts/{node}/history", { params: { path: { node }, query: { limit: 100 } } }))),
  })));
  return (
    <>
      <Card title="Giao dịch trong cảnh báo" flush aside={marked.size ? `Đang tô ${marked.size} giao dịch` : `${transfers.length} giao dịch`}>
        <TransferTable transfers={transfers} marked={marked} caseId={item.case_id} caption="Giao dịch trong cảnh báo" />
      </Card>
      {histories.map(({ node, data, problem }) => (
        <Card key={node} flush title={<>Lịch sử của <Account node={node} caseId={item.case_id} /></>}
          aside={data ? `${data.transfers.length} giao dịch gần nhất · gửi ${data.sent}, nhận ${data.received}` : null}>
          {data ? <TransferTable marked={picked.size ? picked : flagged} caseId={item.case_id} caption="Lịch sử tài khoản"
            transfers={historyTransfers(data.transfers, flagged).map((t, i) => ({ ...t, method: data.transfers[i]?.payment_format }))} />
            : <div className="p-3"><Notice tone="warn">{problemText(problem!)}</Notice></div>}
        </Card>
      ))}
    </>
  );
}

async function Customer({ item, client }: { item: CaseDetail; client: Client }) {
  const { data, problem } = await load(client.GET("/api/v1/parties/{party_id}", { params: { path: { party_id: item.party_id } } }));
  if (!data) return <Notice tone="crit" role="alert">{problemText(problem)}</Notice>;
  const old = data.cases.filter((other) => other.case_id !== item.case_id);
  return (
    <>
      <Card title={data.name ?? "Khách chưa rõ tên"} aside={<Link className={linkClass} href={`/customers/${encodeURIComponent(data.party_id)}`}>Mở trang khách</Link>}>
        <Facts rows={[
          ["Loại khách", (data.kind && KIND[data.kind]) ?? "không rõ"], ["Mã khách", data.party_id], ["Số tài khoản", `${data.accounts.length}`],
          ["Hồ sơ", data.provisional ? "Tạm: tài khoản này không có trong danh sách khách" : "Có trong danh sách khách"],
        ]} />
      </Card>
      <Card title={`Vụ việc trước đây (${old.length})`} flush>
        {old.length === 0 ? <Empty title="Khách chưa từng có vụ việc nào khác" /> : (
          <table className="data-table"><tbody>
            {old.map((other) => (
              <tr key={other.case_id}>
                <td>{dateTime(other.opened_at)}</td>
                <td><Link className={linkClass} href={`/cases/${other.case_id}`}>{other.outcome ? OUTCOME[other.outcome] : STATUS[other.status].label}</Link></td>
                <td>{other.assignee}</td>
              </tr>
            ))}
          </tbody></table>
        )}
      </Card>
    </>
  );
}

function Branch({ item, mine }: { item: CaseDetail; mine: boolean }) {
  const open = ["in_review", "waiting_info", "drafting"].includes(item.status);
  if (item.information_requests.length === 0) {
    return <Card><Empty title="Chưa hỏi chi nhánh câu nào">{mine && open ? "Mở “Hỏi chi nhánh” ở cột bên phải để gửi câu hỏi." : null}</Empty></Card>;
  }
  return item.information_requests.map((request) => (
    <Card key={request.request_id} title={request.recipient} aside={request.answered_at ? <Badge tone="ok">Đã trả lời</Badge> : <Badge tone="warn">Chờ tới {dateTime(request.due_at)}</Badge>}>
      <p className="whitespace-pre-wrap">{request.question}</p>
      <p className="mt-1 text-xs text-muted">{request.asked_by} hỏi lúc {dateTime(request.asked_at)}</p>
      {request.answer ? <p className="mt-3 rounded-md bg-soft p-2.5 whitespace-pre-wrap">{request.answer}</p> : null}
      {!request.answered_at && mine && open ? (
        <div className="mt-3">
          <StepForm action={recordAnswer.bind(null, item.case_id, request.request_id)} submit="Lưu câu trả lời">
            <Field label="Chi nhánh trả lời"><textarea name="answer" required rows={3} className={fieldClass} /></Field>
          </StepForm>
        </div>
      ) : null}
    </Card>
  ));
}

async function Timeline({ id, client }: { id: string; client: Client }) {
  const { data, problem } = await load(client.GET("/api/v1/cases/{case_id}/timeline", { params: { path: { case_id: id } } }));
  if (!data) return <Notice tone="crit" role="alert">{problemText(problem)}</Notice>;
  return (
    <Card title="Diễn biến">
      <ol className="divide-y divide-line">
        {data.map((entry, i) => {
          const detail = entry.detail as { from?: string; to?: string; amount?: number; currency?: string };
          return (
            <li key={i} data-evidence tabIndex={-1} className="grid grid-cols-[130px_1fr] gap-3 py-2 text-[13px]">
              <time dateTime={entry.at} className="text-muted">{dateTime(entry.at)}</time>
              <div>
                <b className="font-medium">{actionText(entry.what)}</b>{entry.actor && entry.actor !== "system" ? ` · ${entry.actor}` : ""}
                {entry.what === "transfer" && detail.from && detail.to ? (
                  <span className="block"><Account node={detail.from} caseId={id} /> → <Account node={detail.to} caseId={id} />, {moneyList({ [detail.currency ?? ""]: detail.amount ?? 0 })}</span>
                ) : <span className="block text-muted">{detailText(entry)}</span>}
              </div>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}

async function Log({ id, client }: { id: string; client: Client }) {
  const { data, problem } = await load(client.GET("/api/v1/cases/{case_id}/audit", { params: { path: { case_id: id } } }));
  if (!data) return <Notice tone="crit" role="alert">{problemText(problem)}</Notice>;
  return (
    <Card title="Ai đã xem và làm gì" flush aside="Nhật ký chỉ thêm, không sửa hay xóa được">
      <div className="max-h-[640px] overflow-auto" tabIndex={0} role="group" aria-label="Nhật ký">
        <table className="data-table">
          <thead><tr><th>Lúc</th><th>Ai</th><th>Việc</th><th>Chi tiết</th></tr></thead>
          <tbody>
            {data.map((event) => (
              <tr key={event.event_id}>
                <td className="whitespace-nowrap">{dateTime(event.at)}</td><td>{event.actor}</td>
                <td>{actionText(event.action)} {event.result === "denied" ? <Badge tone="crit">bị từ chối</Badge> : null}</td>
                <td>{detailText(event)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
