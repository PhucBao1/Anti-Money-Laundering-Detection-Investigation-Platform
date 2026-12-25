"use client";

import { linkClass } from "@fincrime/ui";
import Link from "next/link";
import { useState, useTransition } from "react";

import { revealAccount } from "@/app/actions";
import { fullAccount, maskAccount } from "@/lib/format";

/** An account number, masked until someone asks for it. Asking is recorded. */
export function Account({ node, caseId, link = true }: { node: string; caseId?: string; link?: boolean }) {
  const [shown, setShown] = useState(false);
  const [pending, start] = useTransition();
  const masked = maskAccount(node);
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      {link ? (
        <Link className={linkClass} href={`/accounts/${node}${caseId ? `?case=${caseId}` : ""}`} prefetch={false}>
          {shown ? fullAccount(node) : masked}
        </Link>
      ) : (
        <span>{shown ? fullAccount(node) : masked}</span>
      )}
      {shown ? null : (
        <button
          type="button"
          disabled={pending}
          aria-label={`Hiện đủ số tài khoản ${masked}`}
          title="Hiện đủ số tài khoản. Lần xem này được ghi nhật ký."
          className="rounded border border-line px-1 text-[11px] text-muted hover:bg-soft"
          onClick={() => start(async () => setShown(await revealAccount(node, caseId)))}
        >
          hiện
        </button>
      )}
    </span>
  );
}
