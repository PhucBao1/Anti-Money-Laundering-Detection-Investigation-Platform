"use client";

import { buttonClass, Notice } from "@fincrime/ui";
import { useRouter } from "next/navigation";
import { useRef, useState, useTransition, type ReactNode } from "react";

import type { Outcome } from "@/app/actions";

/**
 * A form that asks once more before it acts, keeps what was typed when the service refuses, and
 * offers to reload when someone else changed the case first.
 */
export function StepForm({ action, submit, confirm, tone = "primary", pendingText = "Đang lưu…", children }: {
  action: (form: FormData) => Promise<Outcome>;
  submit: string;
  /** What is about to happen. Asked before sending. */
  confirm?: string;
  tone?: keyof typeof buttonClass;
  pendingText?: string;
  children?: ReactNode;
}) {
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const [failure, setFailure] = useState<Outcome | null>(null);
  const [pending, start] = useTransition();
  const [form, setForm] = useState<FormData | null>(null);

  const send = (data: FormData) =>
    start(async () => {
      const result = await action(data).catch((): Outcome => ({ ok: false, message: "Mất kết nối. Thử lại." }));
      setFailure(result.ok ? null : result);
      if (result.ok) router.refresh();
    });

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        if (!confirm) return send(data);
        setForm(data);
        dialog.current?.showModal();
      }}
    >
      {children}
      {failure ? (
        <Notice tone="crit" role="alert">
          <p>{failure.message}</p>
          {failure.code === "stale" ? (
            <button type="button" className="mt-1 font-medium underline" onClick={() => { setFailure(null); router.refresh(); }}>
              Tải bản mới
            </button>
          ) : null}
        </Notice>
      ) : null}
      <button type="submit" disabled={pending} className={buttonClass[tone]}>
        {pending ? pendingText : submit}
      </button>
      {confirm ? (
        <dialog ref={dialog} aria-label="Xác nhận" className="m-auto w-[min(420px,92vw)] rounded-lg border border-line bg-card p-4 text-ink">
          <p className="mb-4">{confirm}</p>
          <div className="flex justify-end gap-2">
            <button type="button" className={buttonClass.secondary} onClick={() => dialog.current?.close()}>Quay lại</button>
            <button
              type="button"
              className={buttonClass[tone]}
              onClick={() => { dialog.current?.close(); if (form) send(form); }}
            >
              {submit}
            </button>
          </div>
        </dialog>
      ) : null}
    </form>
  );
}
