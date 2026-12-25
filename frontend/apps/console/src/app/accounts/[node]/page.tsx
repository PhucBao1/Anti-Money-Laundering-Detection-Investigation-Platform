import { Card, Empty, Facts, linkClass, Notice } from "@fincrime/ui";
import type { Metadata } from "next";
import Link from "next/link";

import { Account } from "@/components/account";
import { TransferTable } from "@/components/transfer-table";
import { api, load } from "@/lib/api";
import { historyTransfers } from "@/lib/evidence";
import { moneyList } from "@/lib/format";
import { problemText } from "@/lib/text";

export const metadata: Metadata = { title: "Tài khoản" };

export default async function AccountPage({ params, searchParams }: {
  params: Promise<{ node: string }>;
  searchParams: Promise<{ case?: string }>;
}) {
  const { node } = await params;
  const { case: caseId } = await searchParams;
  const { data, problem } = await load((await api()).GET("/api/v1/accounts/{node}/history", { params: { path: { node }, query: { limit: 200 } } }));
  return (
    <>
      {caseId ? <p className="mb-2 text-[13px]"><Link className={linkClass} href={`/cases/${caseId}`}>← Về vụ việc</Link></p> : null}
      <h1 className="mb-3 text-xl font-semibold">Tài khoản <Account node={node} caseId={caseId} link={false} /></h1>
      {!data ? <Notice tone="warn" role="alert">{problemText(problem)}</Notice> : (
        <>
          <Card title={`${data.transfers.length} giao dịch gần nhất`}
            aside={<Link className={linkClass} href={`/accounts/${node}/flow${caseId ? `?case=${caseId}` : ""}`}>Xem dòng tiền</Link>}>
            <Facts rows={[
              ["Chủ tài khoản", data.party_id ? <Link key="p" className={linkClass} href={`/customers/${encodeURIComponent(data.party_id)}`}>{data.party_id}</Link> : "không rõ"],
              ["Đã gửi", data.sent ? `${data.sent} lần tới ${data.distinct_receivers} tài khoản: ${moneyList(data.sent_totals ?? {})}` : "không có"],
              ["Đã nhận", data.received ? `${data.received} lần từ ${data.distinct_senders} tài khoản: ${moneyList(data.received_totals ?? {})}` : "không có"],
            ]} />
          </Card>
          <Card flush>
            {data.transfers.length === 0 ? <Empty title="Không có giao dịch nào của tài khoản này" />
              : <TransferTable caption="Giao dịch của tài khoản" caseId={caseId}
                  transfers={historyTransfers(data.transfers, new Set()).map((t, i) => ({ ...t, method: data.transfers[i]?.payment_format }))} />}
          </Card>
        </>
      )}
    </>
  );
}
