import { Badge, Card, Empty, Facts, linkClass, Notice } from "@fincrime/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { Account } from "@/components/account";
import { api, load } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { KIND, OUTCOME, problemText, STATUS } from "@/lib/text";

export const metadata: Metadata = { title: "Khách hàng" };

export default async function CustomerPage({ params }: { params: Promise<{ id: string }> }) {
  const id = decodeURIComponent((await params).id);
  const { data, problem } = await load((await api()).GET("/api/v1/parties/{party_id}", { params: { path: { party_id: id } } }));
  if (problem?.code === "not_found") notFound();
  if (!data) return <Notice tone="crit" role="alert">{problemText(problem!)}</Notice>;
  return (
    <>
      <h1 className="mb-3 text-xl font-semibold">{data.name ?? "Khách chưa rõ tên"}</h1>
      <div className="grid items-start gap-3.5 lg:grid-cols-2">
        <Card title={`Tài khoản (${data.accounts.length})`}>
          <Facts rows={[["Loại khách", (data.kind && KIND[data.kind]) ?? "không rõ"], ["Mã khách", data.party_id]]} />
          <ul className="mt-3 max-h-[480px] space-y-1.5 overflow-auto" tabIndex={0} aria-label="Danh sách tài khoản">
            {data.accounts.map((account) => <li key={account}><Account node={account} /></li>)}
          </ul>
        </Card>
        <Card title={`Vụ việc (${data.cases.length})`} flush>
          {data.cases.length === 0 ? <Empty title="Khách chưa có vụ việc nào" /> : (
            <table className="data-table">
              <thead><tr><th>Mở lúc</th><th>Trạng thái</th><th>Người xử lý</th></tr></thead>
              <tbody>
                {data.cases.map((item) => (
                  <tr key={item.case_id}>
                    <td><Link className={linkClass} href={`/cases/${item.case_id}`}>{dateTime(item.opened_at)}</Link></td>
                    <td><Badge tone={STATUS[item.status].tone}>{item.outcome ? OUTCOME[item.outcome] : STATUS[item.status].label}</Badge></td>
                    <td>{item.assignee ?? "chưa có"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
    </>
  );
}
