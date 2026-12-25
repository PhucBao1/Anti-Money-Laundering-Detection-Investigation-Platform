import type { AuditEvent } from "@fincrime/api-client";
import { Card, Empty, linkClass, Notice } from "@fincrime/ui";
import Link from "next/link";

import { CaseTable } from "@/components/case-table";
import { ClaimButton } from "@/components/claim-button";
import { api, load } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { actionText, problemText, QUEUE } from "@/lib/text";

export default async function HomePage() {
  const { data, problem } = await load((await api()).GET("/api/v1/home"));
  if (!data) return <Notice tone="crit" role="alert">{problemText(problem)}</Notice>;
  const waiting = data.sections.filter((section) => section.count > 0);
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">Việc của bạn</h1>
        {data.roles.includes("investigator") ? <span className="ml-auto"><ClaimButton /></span> : null}
      </div>
      {waiting.length === 0 ? <Card><Empty title="Không có việc nào đang chờ bạn" /></Card> : null}
      {waiting.map((section) => (
        <Card key={section.queue} flush title={`${QUEUE[section.queue]?.label ?? section.queue} (${section.count})`}
          aside={section.count > section.cases.length ? <Link className={linkClass} href={`/cases?queue=${section.queue}`}>Xem tất cả</Link> : null}>
          <CaseTable cases={section.cases} />
        </Card>
      ))}
      {data.workload ? (
        <Card title="Ai đang xử lý bao nhiêu" flush>
          {data.workload.length === 0 ? <Empty title="Chưa ai nhận vụ việc nào" /> : (
            <table className="data-table">
              <thead><tr><th>Điều tra viên</th><th className="num">Đang mở</th><th className="num">Quá hạn</th></tr></thead>
              <tbody>
                {data.workload.map((row) => (
                  <tr key={row.assignee}><td>{row.assignee}</td><td className="num">{row.open}</td><td className="num">{row.overdue}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      ) : null}
      {data.refused_actions ? <RefusedActions events={data.refused_actions} /> : null}
    </>
  );
}

function RefusedActions({ events }: { events: AuditEvent[] }) {
  return (
    <Card title="Việc bị từ chối gần đây" flush>
      {events.length === 0 ? <Empty title="Chưa có việc nào bị từ chối" /> : (
        <table className="data-table">
          <thead><tr><th>Lúc</th><th>Ai</th><th>Định làm gì</th><th>Vụ việc</th></tr></thead>
          <tbody>
            {events.map((event) => (
              <tr key={event.event_id}>
                <td>{dateTime(event.at)}</td><td>{event.actor}</td><td>{actionText(event.action)}</td>
                <td>{event.case_id ? <Link className={linkClass} href={`/cases/${event.case_id}?tab=log`}>{event.case_id}</Link> : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}
