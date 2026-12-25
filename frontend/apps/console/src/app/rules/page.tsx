import { getSession } from "@fincrime/auth";
import { Badge, Card, linkClass, Notice } from "@fincrime/ui";
import type { Metadata } from "next";
import Link from "next/link";

import { StepForm } from "@/components/step-form";
import { api, load } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { RULES_STATUS } from "@/lib/rules";
import { problemText } from "@/lib/text";

import { draftRules } from "./actions";

export const metadata: Metadata = { title: "Luật phát hiện" };

export default async function RulesPage() {
  const { data, problem } = await load((await api()).GET("/api/v1/rules"));
  if (!data) return <Notice tone="crit" role="alert">{problemText(problem)}</Notice>;
  const active = data.find((row) => row.status === "active");
  const manager = (await getSession())?.roles.includes("detection_manager");
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">Luật phát hiện</h1>
        {manager && active ? <span className="ml-auto"><StepForm action={draftRules.bind(null, active.version)} submit="Sửa luật" /></span> : null}
      </div>
      <p className="mb-3 text-muted">Bản mới phải chạy thử trên giao dịch cũ và được một quản lý khác duyệt. Duyệt xong khoảng 15 giây là có hiệu lực, không cần khởi động lại gì.</p>
      <Card flush>
        <table className="data-table">
          <thead><tr><th>Bản</th><th>Trạng thái</th><th>Lý do sửa</th><th>Người tạo</th><th>Người duyệt</th><th>Bật lúc</th></tr></thead>
          <tbody>
            {data.filter((row) => row.status !== "discarded").map((row) => (
              <tr key={row.version}>
                <td><Link className={`${linkClass} font-medium`} href={`/rules/${row.version}`}>Bản {row.version}</Link></td>
                <td><Badge tone={RULES_STATUS[row.status].tone}>{RULES_STATUS[row.status].label}</Badge></td>
                <td>{row.version === 1 ? "Bộ luật ban đầu" : (row.reason ?? "")}</td>
                <td>{row.created_by === "system" ? "hệ thống" : row.created_by}<span className="block text-xs text-muted">{dateTime(row.created_at)}</span></td>
                <td>{row.approved_by ?? ""}</td>
                <td>{row.activated_at ? dateTime(row.activated_at) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  );
}
