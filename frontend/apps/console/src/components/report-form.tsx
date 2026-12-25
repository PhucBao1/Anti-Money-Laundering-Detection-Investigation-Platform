"use client";

import type { Report, ReportDraft } from "@fincrime/api-client";
import { buttonClass, Field, fieldClass, Notice } from "@fincrime/ui";
import { useState } from "react";

import { saveReport } from "@/app/actions";
import { StepForm } from "@/components/step-form";
import { CLAUSES, clauseText, CRIMES } from "@/lib/report";

/** The assistant's draft sits beside the form. Nothing of it is in the report until copied. */
export function ReportForm({ caseId, report, draft }: { caseId: string; report: Report; draft?: ReportDraft }) {
  const [content, setContent] = useState(report.content);
  const unsaved = JSON.stringify(content) !== JSON.stringify(report.content);
  const toggle = (name: "clauses" | "crimes", value: string) => setContent({
    ...content, [name]: content[name].includes(value) ? content[name].filter((v) => v !== value) : [...content[name], value],
  });
  const box = (name: "clauses" | "crimes", value: string, label: string) => (
    <label key={value} className="flex min-h-7 items-center gap-2 text-[13px]">
      <input type="checkbox" name={name} value={value} checked={content[name].includes(value)} onChange={() => toggle(name, value)} />{label}
    </label>
  );
  return (
    <>
      {draft ? (
        <div className="mb-4 rounded-md bg-ai-soft p-3">
          <p className="mb-1 font-semibold">Bản nháp của AI</p>
          <h3 className="text-[13px] font-medium">IV.3</h3><p className="mb-2">{draft.description}</p>
          <h3 className="text-[13px] font-medium">IV.4</h3><p className="mb-2">{draft.grounds}</p>
          {draft.clauses.length ? <p className="mb-2 text-[13px]">Gợi ý IV.1: {draft.clauses.map(clauseText).join("; ")}</p> : null}
          <button type="button" className={buttonClass.secondary} onClick={() => setContent({
            ...content, description: draft.description, grounds: draft.grounds, crimes: draft.crimes, clauses: draft.clauses.length ? draft.clauses : content.clauses,
          })}>Chép vào báo cáo</button>
          <p className="mt-2 text-[13px]">Chép xong hãy đọc và sửa. Bạn là người chịu trách nhiệm về nội dung.</p>
        </div>
      ) : null}
      <StepForm action={saveReport.bind(null, caseId, report.revision)} submit="Lưu báo cáo">
        <fieldset className="mb-3">
          <legend className="mb-1 text-[13px] font-medium">IV.1. Dấu hiệu theo Luật 14/2022/QH15</legend>
          <div className="max-h-44 overflow-auto rounded-md border border-line p-2" tabIndex={0} role="group" aria-label="Danh sách dấu hiệu">
            {CLAUSES.map((clause) => box("clauses", clause, clauseText(clause)))}
          </div>
          <p className="mt-1 text-xs text-muted">Phần mô tả khoản chỉ là tóm tắt, cần đối chiếu văn bản luật.</p>
        </fieldset>
        <fieldset className="mb-3">
          <legend className="mb-1 text-[13px] font-medium">IV.2. Mọi giao dịch đã xong chưa</legend>
          {([["yes", true, "Đã xong"], ["no", false, "Chưa xong hết"]] as const).map(([value, meaning, label]) => (
            <label key={value} className="mr-5 inline-flex items-center gap-2"><input type="radio" name="completed" value={value} checked={content.completed === meaning} onChange={() => setContent({ ...content, completed: meaning })} />{label}</label>
          ))}
        </fieldset>
        <Field label="IV.3. Mô tả sự việc" hint="Ai chuyển cho ai, bao nhiêu, khi nào, các bên liên hệ với nhau thế nào.">
          <textarea name="description" rows={9} className={fieldClass} value={content.description} onChange={(e) => setContent({ ...content, description: e.target.value })} />
        </Field>
        <Field label="IV.4. Cơ sở nghi ngờ" hint="Vì sao thấy đáng ngờ, và điều gì còn chưa rõ.">
          <textarea name="grounds" rows={6} className={fieldClass} value={content.grounds} onChange={(e) => setContent({ ...content, grounds: e.target.value })} />
        </Field>
        <fieldset className="mb-3">
          <legend className="mb-1 text-[13px] font-medium">IV.5. Loại tội phạm có thể liên quan</legend>
          {CRIMES.map((crime) => box("crimes", crime, crime))}
          <p className="mt-1 text-xs text-muted">Danh sách rút gọn; mẫu chính thức có 28 loại.</p>
        </fieldset>
      </StepForm>
      {unsaved ? <div className="mt-3" data-unsaved><Notice tone="warn" role="status">Có thay đổi chưa lưu.</Notice></div> : null}
    </>
  );
}
