import type { CaseDetail, Report } from "@fincrime/api-client";
import type { Session } from "@fincrime/auth";
import { Card, Facts, Field, fieldClass, linkClass, Notice } from "@fincrime/ui";
import Link from "next/link";

import { askBranch, takeStep, type Outcome, type Step } from "@/app/actions";
import { ClaimButton } from "@/components/claim-button";
import { StepForm } from "@/components/step-form";
import { dateTime, toLocalInput } from "@/lib/format";
import { DUE_REASON, OUTCOME, REPORT_PART } from "@/lib/text";

/** The right-hand column: always the one thing this person can do now, or who it waits for. */
export function NextStep({ item, session, investigators, report }: {
  item: CaseDetail; session: Session; investigators: string[]; report?: Report;
}) {
  const step = (name: Step) => takeStep.bind(null, item.case_id, name, item.version);
  const is = (role: Session["roles"][number]) => session.roles.includes(role);
  const mine = is("investigator") && item.assignee === session.username;
  const waiting = (who: string) => <p className="text-muted">Đang chờ {who}. Bạn chỉ xem được ở bước này.</p>;

  let title = "Đang chờ";
  let body = waiting(item.assignee ?? "người nhận việc");
  let extra = null;

  if (item.status === "new") {
    if (is("investigator")) {
      title = "Vụ việc chưa ai nhận";
      body = <><p className="mb-3 text-muted">Vụ việc được phát theo hạn, gấp nhất trước.</p><ClaimButton /></>;
    }
  } else if (mine && item.status === "in_review" && !item.assessed) {
    title = "Việc của bạn: ghi nhận định";
    body = (
      <StepForm action={step("assess")} submit="Lưu nhận định" confirm="Nhận định chỉ ghi được một lần. Lưu rồi mới xem được điểm của hệ thống. Lưu chứ?">
        <p className="mb-3 text-[13px] text-muted">Đọc bằng chứng bên trái rồi tự đánh giá. Điểm của model chỉ hiện sau bước này, để không ảnh hưởng tới bạn.</p>
        <Choices name="leaning" legend="Theo bạn, giao dịch này" options={[["suspicious", "Đáng ngờ"], ["not_suspicious", "Không đáng ngờ"], ["unsure", "Chưa chắc"]]} />
        <Field label="Vì sao"><textarea name="reason" required rows={4} className={fieldClass} /></Field>
      </StepForm>
    );
    extra = <Aside item={item} step={step} />;
  } else if (mine && item.status === "in_review") {
    title = "Việc của bạn: kết luận";
    body = <Conclusion step={step} />;
    extra = <Aside item={item} step={step} />;
  } else if (mine && item.status === "waiting_info") {
    title = "Đang chờ thông tin";
    body = (
      <StepForm action={step("resume")} submit="Tiếp tục xử lý ngay" tone="secondary">
        <p className="mb-3">Tự quay lại hàng đợi của bạn lúc {item.snoozed_until ? dateTime(item.snoozed_until) : "có trả lời"}. Hạn của luật vẫn tính.</p>
      </StepForm>
    );
    extra = <Aside item={item} step={step} />;
  } else if (mine && item.status === "drafting") {
    title = "Việc của bạn: lập báo cáo";
    body = (
      <>
        {item.return_reason ? <Notice tone="warn" title="Báo cáo bị trả lại">{item.return_reason}</Notice> : null}
        <p className="mb-3">Hệ thống đã điền phần có sẵn. Bạn viết phần IV rồi lưu, ở thẻ <Link className={`${linkClass} underline`} href={`/cases/${item.case_id}?tab=report`}>Báo cáo</Link>.</p>
        {report && report.missing.length ? (
          <Notice tone="warn" title="Còn thiếu"><ul className="list-disc pl-4">{report.missing.map((part) => <li key={part}>{REPORT_PART[part] ?? part}</li>)}</ul></Notice>
        ) : (
          <>
          <div className="unsaved-reminder"><Notice tone="warn">Lưu báo cáo trước rồi mới trình được.</Notice></div>
          <div className="needs-saved-report"><StepForm action={step("submit")} submit="Trình kiểm soát" confirm="Trình bản đã lưu gần nhất. Trình rồi thì bạn không sửa được nữa, trừ khi báo cáo bị trả lại. Trình chứ?" /></div>
          </>
        )}
      </>
    );
    extra = <details className="px-3.5 pb-3"><summary className="text-[13px] text-accent">Đổi lại kết luận</summary><div className="mt-3"><Conclusion step={step} /></div></details>;
  } else if (item.status === "pending_control" || item.status === "pending_signature") {
    const control = item.status === "pending_control";
    if (is(control ? "controller" : "legal_representative") && item.drafter !== session.username) {
      title = control ? "Việc của bạn: kiểm soát" : "Việc của bạn: ký báo cáo";
      body = (
        <>
          <Report item={item} />
          <StepForm action={step("approve")} submit={control ? "Đồng ý, chuyển ký" : "Ký báo cáo"} confirm={`Bạn ký với tên ${session.username}. Tiếp tục chứ?`} />
          <details className="mt-4">
            <summary className="text-[13px] text-accent">Trả lại cho người lập</summary>
            <div className="mt-2">
              <StepForm action={step("return")} submit="Trả lại" tone="danger">
                <Field label="Cần sửa gì"><textarea name="reason" required rows={3} className={fieldClass} /></Field>
              </StepForm>
            </div>
          </details>
        </>
      );
    } else {
      title = control ? "Đang chờ kiểm soát" : "Đang chờ ký";
      body = <><Report item={item} />{waiting(control ? "người kiểm soát" : "đại diện pháp luật")}</>;
    }
  } else if (item.status === "ready_to_file") {
    title = "Đủ chữ ký, chờ gửi";
    body = mine || is("legal_representative") ? (
      <>
        <Report item={item} />
        <StepForm action={step("file")} submit="Ghi là đã gửi" confirm="Chỉ ghi khi bạn đã gửi báo cáo qua kênh chính thức. Vụ việc sẽ đóng lại.">
          <p className="mb-3 text-[13px] text-muted">Hệ thống không tự gửi cho cơ quan nào. Gửi qua kênh chính thức xong, nhập mã xác nhận vào đây.</p>
          <Field label="Mã xác nhận"><input name="confirmation_code" required className={fieldClass} /></Field>
        </StepForm>
      </>
    ) : <><Report item={item} />{waiting("người gửi báo cáo")}</>;
  } else if (item.status === "filed" || item.status === "closed") {
    title = "Đã xong";
    body = (
      <>
        <Facts rows={[
          ["Kết quả", item.outcome ? OUTCOME[item.outcome] : "không rõ"],
          ["Lý do", item.outcome_reason ?? ""],
          ["Đóng lúc", item.closed_at ? dateTime(item.closed_at) : ""],
          ...(item.confirmation_code ? [["Mã xác nhận", item.confirmation_code] as [string, string]] : []),
        ]} />
        {item.report_summary ? <div className="mt-3"><Report item={item} /></div> : null}
      </>
    );
  }

  const canAssign = is("detection_manager") && ["new", "in_review", "waiting_info", "drafting"].includes(item.status);
  return (
    <>
      <div id="next-step"><Card title={title}>{body}</Card></div>
      {extra ? <Card title="Việc khác">{extra}</Card> : null}
      {canAssign ? (
        <Card title={item.assignee ? "Giao lại" : "Giao việc"}>
          {investigators.length ? (
            <StepForm action={step("assign")} submit="Giao">
              <Field label="Điều tra viên">
                <select name="username" required defaultValue="" className={fieldClass}>
                  <option value="" disabled>Chọn người</option>
                  {investigators.filter((name) => name !== item.assignee).map((name) => <option key={name}>{name}</option>)}
                </select>
              </Field>
            </StepForm>
          ) : <p className="text-muted">Chưa có điều tra viên nào từng đăng nhập.</p>}
        </Card>
      ) : null}
      <Card title="Hạn và người tham gia">
        <Facts rows={[
          ["Hạn", `${dateTime(item.due_at)}: ${DUE_REASON[item.due_reason] ?? item.due_reason}`],
          ["Người xử lý", item.assignee ?? "chưa có"],
          ["Người lập", item.drafter ?? "chưa có"],
          ["Người kiểm soát", item.controller ?? "chưa có"],
          ["Người ký", item.signer ?? "chưa có"],
        ]} />
      </Card>
    </>
  );
}

function Choices({ name, legend, options }: { name: string; legend: string; options: Array<[string, string]> }) {
  return (
    <fieldset className="mb-3">
      <legend className="mb-1 text-[13px] font-medium">{legend}</legend>
      {options.map(([value, label]) => (
        <label key={value} className="flex items-center gap-2 py-1"><input type="radio" name={name} value={value} required />{label}</label>
      ))}
    </fieldset>
  );
}

type StepAction = (name: Step) => (form: FormData) => Promise<Outcome>;

function Conclusion({ step }: { step: StepAction }) {
  return (
    <StepForm action={step("conclude")} submit="Lưu kết luận" confirm="Kết luận “Đáng ngờ” sẽ mở phần lập báo cáo và bắt đầu tính hạn 1 ngày làm việc. Hai lựa chọn còn lại đóng vụ việc. Lưu chứ?">
      <Choices name="conclusion" legend="Kết luận" options={[["suspicious", "Đáng ngờ, cần báo cáo"], ["not_suspicious", "Không đáng ngờ, đóng"], ["inconclusive", "Chưa đủ căn cứ, đóng"]]} />
      <Field label="Lý do"><textarea name="reason" required rows={4} className={fieldClass} /></Field>
      <label className="mb-3 flex items-start gap-2 text-[13px]">
        <input type="checkbox" name="crime_signs" className="mt-0.5" />
        <span>Có dấu hiệu tội phạm. Hạn báo cáo còn 24 giờ.</span>
      </label>
    </StepForm>
  );
}

function Report({ item }: { item: CaseDetail }) {
  return (
    <div className="mb-3">
      <h3 className="mb-1 text-[13px] font-medium">Báo cáo do {item.drafter} lập</h3>
      <p className="max-h-72 overflow-auto rounded-md bg-soft p-2.5 text-[13px] whitespace-pre-wrap" tabIndex={0}>{item.report_summary}</p>
      <p className="mt-1.5"><Link className={`${linkClass} underline`} href={`/cases/${item.case_id}?tab=report`}>Đọc cả báo cáo</Link></p>
    </div>
  );
}

function Aside({ item, step }: { item: CaseDetail; step: StepAction }) {
  // Never offer a time past the legal deadline: the service would refuse it.
  const latest = toLocalInput(item.due_at);
  return (
    <div className="space-y-2">
      <details>
        <summary className="text-[13px] text-accent">Hỏi chi nhánh</summary>
        <div className="mt-2">
          <StepForm action={askBranch.bind(null, item.case_id, item.version)} submit="Gửi câu hỏi" confirm="Chi nhánh sẽ đọc nguyên văn câu này. Đảm bảo không nhắc gì tới việc xem xét khách. Gửi chứ?">
            <Field label="Gửi tới"><input name="recipient" required placeholder="Chi nhánh Quận 1" className={fieldClass} /></Field>
            <Field label="Câu hỏi" hint="Hỏi như công việc thường ngày. Từ ngữ làm lộ vụ việc sẽ bị chặn."><textarea name="question" required rows={3} className={fieldClass} /></Field>
            <Field label="Cần trả lời trước" hint={`Muộn nhất ${dateTime(item.due_at)}`}><input type="datetime-local" name="due_at" required max={latest} className={fieldClass} /></Field>
          </StepForm>
        </div>
      </details>
      {item.status === "in_review" ? (
        <details>
          <summary className="text-[13px] text-accent">Tạm hoãn</summary>
          <div className="mt-2">
            <StepForm action={step("snooze")} submit="Hoãn" tone="secondary">
              <Field label="Tới lúc" hint={`Muộn nhất ${dateTime(item.due_at)}. Hạn của luật vẫn tính.`}><input type="datetime-local" name="until" required max={latest} className={fieldClass} /></Field>
              <Field label="Lý do"><input name="reason" required className={fieldClass} /></Field>
            </StepForm>
          </div>
        </details>
      ) : null}
    </div>
  );
}
