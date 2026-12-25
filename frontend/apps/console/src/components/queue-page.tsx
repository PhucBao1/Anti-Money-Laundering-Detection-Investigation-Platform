import { Card, Empty, linkClass, Notice } from "@fincrime/ui";
import Link from "next/link";

import { CaseTable } from "@/components/case-table";
import { ClaimButton } from "@/components/claim-button";
import { api, load } from "@/lib/api";
import { problemText, QUEUE } from "@/lib/text";

const PAGE = 50;

export async function QueuePage({ title, path, tabs, chosen, limit, canClaim = false }: {
  title: string;
  path: string;
  tabs: string[];
  chosen?: string;
  limit?: string;
  canClaim?: boolean;
}) {
  const queue = chosen && QUEUE[chosen] ? chosen : (tabs[0] ?? "open");
  const size = Math.min(Math.max(Number(limit) || PAGE, 1), 500);
  const { data, problem } = await load((await api()).GET("/api/v1/queues/{queue_id}/cases", {
    params: { path: { queue_id: queue }, query: { limit: size } },
  }));
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">{title}</h1>
        {canClaim ? <span className="ml-auto"><ClaimButton /></span> : null}
      </div>
      <nav aria-label="Hàng đợi" className="mb-3 flex gap-1 overflow-x-auto border-b border-line">
        {tabs.map((name) => (
          <Link key={name} href={`${path}?queue=${name}`} aria-current={name === queue ? "page" : undefined}
            className="border-b-2 border-transparent px-3 py-2 whitespace-nowrap text-muted hover:text-ink aria-[current=page]:border-accent aria-[current=page]:font-semibold aria-[current=page]:text-ink">
            {QUEUE[name]!.label}
          </Link>
        ))}
      </nav>
      {data ? (
        <Card flush>
          {data.length === 0 ? <Empty title={QUEUE[queue]!.empty} /> : <CaseTable cases={data} />}
        </Card>
      ) : <Notice tone="crit" role="alert">{problemText(problem)}</Notice>}
      {data && data.length > 0 ? (
        <p className="text-[13px] text-muted">
          Hạn gần nhất nằm trên. Đang hiện {data.length} vụ việc.{" "}
          {data.length === size && size < 500
            ? <Link className={`${linkClass} underline`} href={`${path}?queue=${queue}&limit=${size + PAGE}`} scroll={false}>Hiện thêm {PAGE}</Link> : null}
        </p>
      ) : null}
    </>
  );
}
