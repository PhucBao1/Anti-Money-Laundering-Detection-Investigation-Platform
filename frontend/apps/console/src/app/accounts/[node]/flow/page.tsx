import { Card, linkClass, Notice } from "@fincrime/ui";
import type { Metadata } from "next";
import Link from "next/link";

import { Account } from "@/components/account";
import { MoneyFlow } from "@/components/money-flow";
import { TransferTable } from "@/components/transfer-table";
import { api, load } from "@/lib/api";
import { evidenceTransfers, historyTransfers } from "@/lib/evidence";
import { problemText } from "@/lib/text";

export const metadata: Metadata = { title: "Dòng tiền" };
const LIMIT = 100;

export default async function FlowPage({ params, searchParams }: {
  params: Promise<{ node: string }>;
  searchParams: Promise<{ case?: string; hops?: string }>;
}) {
  const { node } = await params;
  const { case: caseId, hops: wanted } = await searchParams;
  const hops = wanted === "2" ? 2 : 1;
  const client = await api();
  const [graph, evidence] = await Promise.all([
    load(client.GET("/api/v1/accounts/{node}/graph", { params: { path: { node }, query: { hops, limit: LIMIT } } })),
    caseId ? load(client.GET("/api/v1/cases/{case_id}/evidence", { params: { path: { case_id: caseId } } })) : null,
  ]);
  const flagged = evidenceTransfers(evidence?.data ?? []);
  const flaggedIds = new Set(flagged.map((t) => t.id));
  // The case's own transfers stay in the picture even when the newest hundred do not reach them.
  const seen = historyTransfers(graph.data?.edges ?? [], flaggedIds);
  const ids = new Set(seen.map((t) => t.id));
  const transfers = [...new Map([...seen, ...flagged.filter((t) => !ids.has(t.id))].map((t) => [t.id, t])).values()];
  const link = (n: number) => `/accounts/${node}/flow?hops=${n}${caseId ? `&case=${caseId}` : ""}`;
  return (
    <>
      {caseId ? <p className="mb-2 text-[13px]"><Link className={linkClass} href={`/cases/${caseId}`}>← Về vụ việc</Link></p> : null}
      <h1 className="mb-3 text-xl font-semibold">Dòng tiền quanh <Account node={node} caseId={caseId} link={false} /></h1>
      {graph.problem ? <Notice tone="warn" role="alert">{problemText(graph.problem)}</Notice> : null}
      <Card title={`${transfers.length} giao dịch`} aside={
        <nav aria-label="Độ rộng" className="flex gap-3">
          {[1, 2].map((n) => (
            <Link key={n} href={link(n)} aria-current={n === hops ? "true" : undefined} className={`${linkClass} aria-[current=true]:font-semibold aria-[current=true]:text-ink`}>
              {n === 1 ? "Đối tác trực tiếp" : "Thêm một vòng đối tác"}
            </Link>
          ))}
        </nav>
      }>
        <MoneyFlow transfers={transfers} centre={node} />
        <p className="mt-2 text-xs text-muted">Mỗi vòng lấy tối đa {LIMIT} giao dịch gần nhất. Tài khoản lớn có thể còn giao dịch cũ hơn.</p>
      </Card>
      <Card title="Cùng nội dung, dạng bảng" flush><TransferTable transfers={transfers} marked={flaggedIds} caseId={caseId} caption="Giao dịch trong sơ đồ" /></Card>
    </>
  );
}
