"use client";

import { buttonClass } from "@fincrime/ui";
import { useState, useTransition } from "react";

import { claimNext } from "@/app/actions";

export function ClaimButton() {
  const [message, setMessage] = useState("");
  const [pending, start] = useTransition();
  return (
    <span className="inline-flex items-center gap-2">
      <span role="status" className="text-[13px] text-muted">{message}</span>
      <button
        type="button"
        id="claim-next"
        disabled={pending}
        className={buttonClass.primary}
        onClick={() => start(async () => setMessage((await claimNext())?.message ?? ""))}
      >
        {pending ? "Đang lấy…" : "Lấy vụ tiếp theo"}
      </button>
    </span>
  );
}
