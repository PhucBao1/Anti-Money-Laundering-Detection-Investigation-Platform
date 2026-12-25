import type { RulesVersion, Simulation } from "@fincrime/api-client";
import { getSession } from "@fincrime/auth";
import { Badge, Card, Facts, Field, fieldClass, linkClass, Notice } from "@fincrime/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { StepForm } from "@/components/step-form";
import { api, load } from "@/lib/api";
import { dateTime, number } from "@/lib/format";
import { changes, COMPARE, FIELD_LABEL, RULE_NAME, RULES_STATUS, TYPOLOGY } from "@/lib/rules";
import { problemText } from "@/lib/text";

import { draftRules, saveAndSimulate, takeRulesStep } from "../actions";

export const metadata: Metadata = { title: "Bản luật" };

export default async function RulesVersionPage({ params }: { params: Promise<{ version: string }> }) {
  const version = Number((await params).version);
  if (!Number.isInteger(version)) notFound();
  const { data, problem } = await load((await api()).GET("/api/v1/rules/{version}", { params: { path: { version } } }));
  if (problem?.code === "not_found") notFound();
  if (!data) return <Notice tone="crit" role="alert">{problemText(problem!)}</Notice>;
  const manager = !!(await getSession())?.roles.includes("detection_manager");
  const editable = manager && ["draft", "simulated"].includes(data.status);
  const different = changes(data.base_rules, data.rules);
  return (
    <>
      <p className="mb-2 text-[13px]"><Link className={linkClass} href="/rules">← Mọi bản luật</Link></p>
      <div className="mb-3 flex flex-wrap items-center gap-2.5">
        <h1 className="text-xl font-semibold">Bản {data.version}</h1>
        <Badge tone={RULES_STATUS[data.status].tone}>{RULES_STATUS[data.status].label}</Badge>
        {data.based_on ? <span className="text-[13px] text-muted">sửa từ bản {data.based_on}</span> : null}
      </div>
      {data.return_reason ? <Notice tone="warn" title="Bản này bị trả lại">{data.return_reason}</Notice> : null}
      <div className="grid items-start gap-3.5 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0">
          {data.simulation ? <Result result={data.simulation} against={data.simulated_against!} version={data.version} /> : null}
          {editable ? (
            <Card title="Ngưỡng và điểm">
              <StepForm key={data.revision} action={saveAndSimulate.bind(null, data.version, data.revision)}
                submit={data.simulation ? "Lưu và chạy thử lại" : "Lưu và chạy thử"} pendingText="Đang chạy thử, mất khoảng 20 giây…">
                <RuleTable data={data} editable />
              </StepForm>
            </Card>
          ) : <Card title="Ngưỡng và điểm"><RuleTable data={data} editable={false} /></Card>}
        </div>
        <aside aria-label="Việc cần làm">
          <Task data={data} manager={manager} changed={different.length > 0} />
          {data.based_on ? (
            <Card title={`Khác bản ${data.based_on}`}>
              {different.length ? <ul className="list-disc space-y-1 pl-4 text-[13px]">{different.map((line) => <li key={line}>{line}</li>)}</ul>
                : <p className="text-muted">Chưa đổi gì.</p>}
            </Card>
          ) : null}
          <Card title="Ai đã làm gì">
            <Facts rows={[
              ["Tạo", `${data.created_by === "system" ? "hệ thống" : data.created_by}, ${dateTime(data.created_at)}`],
              ["Gửi duyệt", data.submitted_by ? `${data.submitted_by}, ${dateTime(data.submitted_at!)}` : "chưa"],
              ["Duyệt", data.approved_by ? `${data.approved_by}, ${dateTime(data.activated_at!)}` : data.version === 1 ? "bản ban đầu" : "chưa"],
              ...(data.retired_at ? [["Tắt", dateTime(data.retired_at)] as [string, string]] : []),
            ]} />
          </Card>
        </aside>
      </div>
    </>
  );
}

function Task({ data, manager, changed }: { data: RulesVersion; manager: boolean; changed: boolean }) {
  const step = (name: Parameters<typeof takeRulesStep>[1]) => takeRulesStep.bind(null, data.version, name, data.revision);
  if (!manager) return null;
  if (data.status === "draft") {
    return (
      <Card title="Việc của bạn: sửa và chạy thử">
        <p className="mb-3 text-[13px] text-muted">Đổi các con số bên trái rồi bấm “Lưu và chạy thử”. Chưa chạy thử thì chưa gửi duyệt được.</p>
        <StepForm action={step("discard")} submit="Bỏ bản nháp" tone="danger" confirm="Bỏ bản nháp này chứ?" />
      </Card>
    );
  }
  if (data.status === "simulated") {
    return (
      <Card title="Việc của bạn: gửi duyệt">
        {data.simulated_against !== data.active_version ? <Notice tone="warn">Bản đang bật đã đổi từ lúc chạy thử. Chạy thử lại trước khi gửi.</Notice> : null}
        {changed ? (
          <StepForm action={step("submit")} submit="Gửi duyệt" confirm="Gửi rồi thì không sửa được nữa, trừ khi bị trả lại. Gửi chứ?">
            <Field label="Lý do sửa" hint="Người duyệt đọc phần này cùng kết quả chạy thử."><textarea name="reason" rows={4} required className={fieldClass} /></Field>
          </StepForm>
        ) : <p className="text-muted">Bản này chưa đổi gì so với bản {data.based_on}.</p>}
      </Card>
    );
  }
  if (data.status === "pending") {
    return (
      <Card title={data.worked_on ? "Đang chờ duyệt" : "Việc của bạn: duyệt"}>
        <p className="mb-3 whitespace-pre-wrap"><b className="font-medium">Lý do sửa:</b> {data.reason}</p>
        {data.worked_on ? <p className="text-muted">Bạn đã tham gia sửa bản này nên phải để quản lý khác duyệt.</p> : (
          <>
            <StepForm action={step("approve")} submit="Duyệt và bật" confirm={`Bản ${data.version} sẽ thay bản ${data.active_version} trong khoảng 15 giây. Bật chứ?`} />
            <details className="mt-4">
              <summary className="text-[13px] text-accent">Trả lại</summary>
              <div className="mt-2">
                <StepForm action={step("return")} submit="Trả lại" tone="danger">
                  <Field label="Cần sửa gì"><textarea name="reason" rows={3} required className={fieldClass} /></Field>
                </StepForm>
              </div>
            </details>
          </>
        )}
      </Card>
    );
  }
  return (
    <Card title={data.status === "active" ? "Đang có hiệu lực" : "Bản cũ"}>
      <p className="mb-3 text-[13px] text-muted">
        {data.status === "active" ? "Bản đã bật không sửa được. Muốn đổi thì tạo bản mới từ bản này." : "Muốn dùng lại thì tạo bản mới từ bản này, rồi chạy thử và duyệt như thường."}
      </p>
      <StepForm action={draftRules.bind(null, data.version)} submit="Tạo bản mới từ bản này" tone="secondary" />
    </Card>
  );
}

function RuleTable({ data, editable }: { data: RulesVersion; editable: boolean }) {
  const { rules } = data;
  const narrow = `${fieldClass} w-28! text-right`;
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <label htmlFor="alert_at">Giao dịch cần người xem khi tổng điểm từ</label>
        {editable ? <input id="alert_at" name="alert_at" type="number" step="0.01" min="0.01" max="1" required defaultValue={rules.alert_at} className={narrow} />
          : <b>{number(rules.alert_at)}</b>}
        <span className="text-[13px] text-muted">Luật chỉ đưa ra để người xem, không tự chặn tiền.</span>
      </div>
      <div className="overflow-x-auto">
        <table className="data-table">
          <thead><tr><th>Bật</th><th>Luật</th><th>Điều kiện</th><th className="num">Điểm</th></tr></thead>
          <tbody>
            {rules.rules.map((rule) => {
              const name = RULE_NAME[rule.rule_id] ?? rule.rule_id;
              return (
                <tr key={rule.rule_id}>
                  <td>{editable ? <input type="checkbox" name={`${rule.rule_id}.enabled`} defaultChecked={rule.enabled} aria-label={`Bật luật ${name}`} />
                    : rule.enabled ? "Bật" : "Tắt"}</td>
                  <td>
                    <b className="font-medium">{name}</b>
                    <span className="block text-xs text-muted">
                      {rule.rule_id}
                      {rule.basis ? ` · gần với khoản ${rule.basis.split(".")[1]} Điều ${rule.basis.split(".")[0]}` : ""}
                      {rule.unless ? ` · bỏ qua nếu ${RULE_NAME[rule.unless]?.toLowerCase()} đã khớp` : ""}
                    </span>
                  </td>
                  <td>
                    {rule.conditions.filter((c) => c.threshold).map((c) => {
                      const label = `${FIELD_LABEL[c.field] ?? c.field} ${COMPARE[c.compare]}`;
                      return (
                        <label key={c.field} className="mb-1 flex items-center justify-end gap-2">
                          <span>{label}</span>
                          {editable ? <input name={`${rule.rule_id}.${c.field}`} type="number" step="any" min="0" required defaultValue={c.value} aria-label={`${name}: ${label}`} className={narrow} />
                            : <b className="w-28 text-right">{number(c.value)}</b>}
                        </label>
                      );
                    })}
                    {rule.conditions.every((c) => !c.threshold) ? <span className="text-muted">Không có ngưỡng</span> : null}
                  </td>
                  <td className="num">{editable ? <input name={`${rule.rule_id}.weight`} type="number" step="0.01" min="0" max="1" required defaultValue={rule.weight} aria-label={`${name}: điểm`} className={`${fieldClass} w-24! text-right`} />
                    : number(rule.weight)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-2 mb-3 text-xs text-muted">Số tiền so theo loại tiền của chính giao dịch, chưa quy đổi. Điều khoản là của Luật 14/2022/QH15, chỉ để gợi ý khi lập báo cáo; cần đối chiếu văn bản gốc.</p>
    </>
  );
}

function Result({ result, against, version }: { result: Simulation; against: number; version: number }) {
  const { chains } = result;
  // The history ends with days that have almost no traffic, which would flatter the average.
  const busyDays = result.by_day.filter((day) => day.current + day.proposed > 0).length || 1;
  const perDay = (n: number) => number(Math.round(n / busyDays));
  const worst = [...result.by_typology].sort((a, b) => b.lost - a.lost)[0];
  const rows: Array<[string, string, string]> = [
    [`Giao dịch bị luật gắn cờ mỗi ngày (${busyDays} ngày có cảnh báo)`, perDay(result.alerts.current), perDay(result.alerts.proposed)],
    ["Số tài khoản gửi bị gắn cờ", number(result.senders.current), number(result.senders.proposed)],
    ["Giao dịch rửa tiền bị gắn cờ", number(result.laundering.current), number(result.laundering.proposed)],
    [`Chuỗi rửa tiền bắt được, trên ${number(chains.total)}`, number(chains.current), number(chains.proposed)],
  ];
  return (
    <Card title="Kết quả chạy thử" aside={`${number(result.transfers)} giao dịch, ${result.days} ngày`}>
      <Notice tone={chains.lost > 0 ? "warn" : "neutral"}
        title={chains.lost > 0 ? `Bật bản này sẽ mất ${number(chains.lost)} chuỗi rửa tiền đang bắt được` : "Không mất chuỗi rửa tiền nào đang bắt được"}>
        {chains.lost > 0 && worst ? `Mất nhiều nhất ở kiểu “${TYPOLOGY[worst.typology] ?? worst.typology}”: ${number(worst.lost)} chuỗi. ` : ""}
        {chains.gained > 0 ? `Bắt thêm ${number(chains.gained)} chuỗi. ` : ""}
        {chains.current === 0 && chains.proposed === 0 ? "Nhưng cả hai bản đều không bắt được chuỗi nào." : ""}
      </Notice>
      <table className="data-table">
        <caption className="sr-only">So bản {version} với bản {against}</caption>
        <thead><tr><th /><th className="num">Bản {against} (đang bật lúc chạy)</th><th className="num">Bản {version}</th></tr></thead>
        <tbody>{rows.map(([label, a, b]) => <tr key={label}><td>{label}</td><td className="num">{a}</td><td className="num"><b>{b}</b></td></tr>)}</tbody>
      </table>
      <details className="mt-3">
        <summary className="text-[13px] text-accent">Theo kiểu rửa tiền, từng luật và từng ngày</summary>
        <div className="mt-2 grid gap-4 2xl:grid-cols-2">
          <Table title="Chuỗi bắt được theo kiểu" head={["Kiểu", "Có", `Bản ${against}`, `Bản ${version}`, "Mất", "Thêm"]}
            rows={result.by_typology.map((r) => [TYPOLOGY[r.typology] ?? r.typology, r.total, r.current, r.proposed, r.lost, r.gained])} />
          <Table title="Số lần từng luật khớp" head={["Luật", `Bản ${against}`, `Bản ${version}`]}
            rows={result.by_rule.map((r) => [RULE_NAME[r.rule_id] ?? r.rule_id, r.current, r.proposed])} />
          <Table title="Giao dịch bị gắn cờ từng ngày" head={["Ngày", `Bản ${against}`, `Bản ${version}`]}
            rows={result.by_day.map((r) => [r.day.split("-").reverse().slice(0, 2).join("/"), r.current, r.proposed])} />
        </div>
      </details>
      <p className="mt-3 text-xs text-muted">Chỉ tính phần do luật gắn cờ. Model chấm riêng, nên một chuỗi ở đây “không bắt được” vẫn có thể bị model hoặc bản quét vòng tiền bắt.</p>
    </Card>
  );
}

function Table({ title, head, rows }: { title: string; head: string[]; rows: Array<[string, ...number[]]> }) {
  return (
    <div className="overflow-x-auto">
      <h3 className="mb-1 text-[13px] font-medium">{title}</h3>
      <table className="data-table">
        <thead><tr>{head.map((name, i) => <th key={name} className={i ? "num" : undefined}>{name}</th>)}</tr></thead>
        <tbody>{rows.map(([name, ...values]) => (
          <tr key={name}><td className="whitespace-nowrap">{name}</td>{values.map((value, i) => <td key={i} className="num">{number(value)}</td>)}</tr>
        ))}</tbody>
      </table>
    </div>
  );
}
