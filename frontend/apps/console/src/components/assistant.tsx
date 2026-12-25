import type { Assistant, AssistantFact, AssistantRun, TextPart } from "@fincrime/api-client";
import { Badge, Card, Field, fieldClass, linkClass, Notice } from "@fincrime/ui";
import Link from "next/link";
import type { ReactNode } from "react";

import { askAssistant, startAssistant, stopAssistant } from "@/app/actions";
import { Account } from "@/components/account";
import { StepForm } from "@/components/step-form";
import { WaitForAssistant } from "@/components/wait-for-assistant";
import { dateTime } from "@/lib/format";

const SUGGESTION = {
  report: "Nên lập báo cáo giao dịch đáng ngờ",
  look_further: "Nên tìm hiểu thêm rồi mới kết luận",
  close: "Có thể đóng vụ việc",
};
const FAILURE: Record<string, string> = {
  no_grounded_answer: "AI viết hai lần đều không qua được bước kiểm tra với bằng chứng, nên bản đó bị bỏ.",
  over_budget: "Đã hết ngân sách AI của hôm nay. Mai dùng tiếp được.",
  unavailable: "Dịch vụ AI không trả lời.",
  leak: "Hệ thống chặn không gửi, vì chưa che được hết thông tin khách. Báo quản trị.",
};

/** What the assistant found, both ways, and a place to ask about this case. */
export function AssistantCard({ caseId, assistant, canAsk, canRewrite }: {
  caseId: string; assistant: Assistant; canAsk: boolean; canRewrite: boolean;
}) {
  const brief = assistant.runs.find((run) => run.task === "brief");
  const questions = assistant.runs.filter((run) => run.task === "question");
  const again = canRewrite && assistant.enabled
    ? <StepForm action={startAssistant.bind(null, caseId, "brief")} submit={brief ? "Viết lại" : "Nhờ AI xem"} pendingText="Đang gửi…" tone="secondary" /> : null;
  if (!assistant.enabled && assistant.runs.length === 0) {
    return <Card id="assistant" title="Trợ lý AI"><p className="text-muted">Trợ lý AI đang tắt. Vụ việc vẫn xử lý được như thường.</p></Card>;
  }
  return (
    <Card id="assistant" title={<>Trợ lý AI <Badge tone="ai">AI viết</Badge></>} aside="Chỉ là gợi ý. Mọi con số do hệ thống điền từ dữ liệu">
      <WaitForAssistant caseId={caseId} busy={assistant.runs.some(isBusy)} />
      {assistant.out_of_date ? <Notice tone="warn" title="Có bằng chứng mới sau khi AI viết">Phần dưới đây chưa tính tới bằng chứng đó.</Notice> : null}
      {brief ? <State caseId={caseId} run={brief} canStop={canRewrite} waiting="Đang đọc bằng chứng và cân nhắc hai phía…" /> : null}
      {brief?.brief ? <Brief caseId={caseId} brief={brief.brief} /> : null}
      {!brief && !again ? <p className="text-muted">Chưa ai nhờ AI xem vụ này.</p> : null}
      {again && (!brief || !isBusy(brief)) ? <div className="mt-3">{again}</div> : null}

      {questions.length || canAsk ? <h3 className="mt-5 mb-2 border-t border-line pt-3 text-[14px] font-semibold">Hỏi về vụ này</h3> : null}
      <ul className="space-y-3">
        {questions.map((run) => (
          <li key={run.run_id}>
            <p className="font-medium">{run.question}</p>
            <p className="text-xs text-muted">{run.asked_by}, {dateTime(run.created_at)}</p>
            <State caseId={caseId} run={run} canStop={canAsk} waiting="Đang tìm trong bằng chứng…" />
            {run.answer ? (
              <div className="mt-1 rounded-md bg-soft p-2.5">
                {run.answer.answered ? null : <p className="mb-1 text-[13px] font-medium text-warn">Bằng chứng chưa đủ để trả lời</p>}
                {run.answer.sentences.map((sentence, i) => <p key={i}><Parts parts={sentence.segments} caseId={caseId} /></p>)}
                <Sources caseId={caseId} facts={run.answer.facts} ids={[...new Set(run.answer.sentences.flatMap((s) => s.evidence))]} />
              </div>
            ) : null}
          </li>
        ))}
      </ul>
      {canAsk && assistant.enabled ? (
        <div className="mt-3">
          <StepForm key={questions.length} action={askAssistant.bind(null, caseId)} submit="Hỏi" pendingText="Đang gửi…" tone="secondary">
            <Field label="Câu hỏi cho trợ lý" hint="AI chỉ biết bằng chứng của vụ này. Đừng ghi tên người ngoài vụ việc.">
              <input name="question" required minLength={3} maxLength={500} className={fieldClass} placeholder="Tiền có được chuyển đi ngay sau khi nhận không?" />
            </Field>
          </StepForm>
        </div>
      ) : null}
    </Card>
  );
}

export function isBusy(run: AssistantRun): boolean {
  return run.status === "queued" || run.status === "running";
}

export function State({ caseId, run, canStop, waiting }: { caseId: string; run: AssistantRun; canStop: boolean; waiting: string }) {
  if (isBusy(run)) {
    return (
      <div role="status" className="my-2 flex items-center gap-3 text-muted">
        <span>{waiting}</span>
        {canStop ? <StepForm action={stopAssistant.bind(null, caseId, run.run_id)} submit="Dừng" pendingText="Đang dừng…" tone="secondary" /> : null}
      </div>
    );
  }
  if (run.status === "stopped") return <p className="my-2 text-muted">Đã dừng.</p>;
  if (run.status === "failed") return <Notice tone="warn" title="AI chưa trả lời được">{FAILURE[run.failure ?? ""] ?? FAILURE.unavailable}</Notice>;
  return null;
}

function Brief({ caseId, brief }: { caseId: string; brief: NonNullable<AssistantRun["brief"]> }) {
  const side = (title: string, points: typeof brief.supporting, none: string) => (
    <section>
      <h3 className="mb-1.5 text-[13px] font-semibold">{title}</h3>
      {points.length === 0 ? <p className="text-muted">{none}</p> : (
        <ul className="space-y-2.5">
          {points.map((point, i) => (
            <li key={i}><Parts parts={point.segments} caseId={caseId} /><Sources caseId={caseId} facts={brief.facts} ids={point.evidence} /></li>
          ))}
        </ul>
      )}
    </section>
  );
  return (
    <>
      <div className="grid gap-4 lg:grid-cols-2">
        {side("Điều đáng ngờ", brief.supporting, "AI không thấy điều gì đáng ngờ.")}
        {side("Có thể là bình thường vì", brief.against, "AI không tìm thấy lời giải thích bình thường nào.")}
      </div>
      <section className="mt-4">
        <h3 className="mb-1.5 text-[13px] font-semibold">Chưa biết</h3>
        <ul className="space-y-2">
          {brief.unknown.map((item, i) => (
            <li key={i}><Parts parts={item.segments} caseId={caseId} /><span className="block text-[13px] text-muted">Nên làm: <Parts parts={item.next_step} caseId={caseId} /></span></li>
          ))}
        </ul>
      </section>
      <details className="mt-4">
        <summary className="text-[13px] text-accent">Xem gợi ý kết luận của AI</summary>
        <div className="mt-2 rounded-md bg-ai-soft p-2.5"><p className="font-medium">{SUGGESTION[brief.suggestion]}</p><Parts parts={brief.reason} caseId={caseId} /></div>
      </details>
    </>
  );
}

/** Account numbers stay masked, as everywhere else. */
export function Parts({ parts, caseId }: { parts: TextPart[]; caseId: string }): ReactNode {
  return parts.map((part, i) => (part.account ? <Account key={i} node={part.account} caseId={caseId} link={false} /> : <span key={i}>{part.text}</span>));
}

function Sources({ caseId, facts, ids }: { caseId: string; facts: AssistantFact[]; ids: string[] }) {
  const used = facts.filter((fact) => ids.includes(fact.id));
  if (used.length === 0) return null;
  return (
    <details className="mt-0.5 text-[13px]">
      <summary className="text-accent">Dựa vào {used.length} bằng chứng</summary>
      <ul className="mt-1 space-y-1.5 border-l-2 border-line pl-2.5">
        {used.map((fact) => (
          <li key={fact.id}>
            {fact.untrusted ? <Badge tone="warn">Lời người ngoài</Badge> : null} <Parts parts={fact.segments} caseId={caseId} />{" "}
            {fact.transactions.length ? (
              <Link className={`${linkClass} underline`} scroll={false} href={`/cases/${caseId}?tab=transactions&tx=${fact.transactions.slice(0, 50).join(",")}`}>
                xem {fact.transactions.length} giao dịch
              </Link>
            ) : null}
          </li>
        ))}
      </ul>
    </details>
  );
}
