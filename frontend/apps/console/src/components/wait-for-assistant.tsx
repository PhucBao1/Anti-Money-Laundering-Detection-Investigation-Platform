"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { assistantBusy } from "@/app/actions";

/** Reloads the page once the answer is there. Asks a question that is not logged as a view. */
export function WaitForAssistant({ caseId, busy }: { caseId: string; busy: boolean }) {
  const router = useRouter();
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(async () => {
      if (!(await assistantBusy(caseId).catch(() => true))) {
        clearInterval(timer);
        router.refresh();
      }
    }, 2_000);
    return () => clearInterval(timer);
  }, [busy, caseId, router]);
  return null;
}
