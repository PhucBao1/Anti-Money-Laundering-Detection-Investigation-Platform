"use client";

import { buttonClass } from "@fincrime/ui";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef } from "react";

const KEYS: Array<[string, string]> = [
  ["N", "Lấy vụ tiếp theo"],
  ["J / K", "Bằng chứng kế tiếp, trước đó"],
  ["C", "Tới ô việc cần làm"],
  ["G", "Tới dòng tiền"],
  ["T", "Tới diễn biến"],
  ["?", "Xem các phím này"],
];

/** Keys move around and open things. None of them submits or closes a case. */
export function Shortcuts() {
  const router = useRouter();
  const pathname = usePathname();
  const help = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (target.closest("input, textarea, select, [contenteditable], dialog")) return;
      const inCase = /^\/cases\/case_/.test(pathname);
      const jump = (id: string, tab: string) => {
        const element = document.getElementById(id);
        if (element) {
          element.scrollIntoView({ block: "start" });
          element.focus({ preventScroll: true });
        } else router.push(`${pathname}?tab=${tab}`);
      };
      switch (event.key.toLowerCase()) {
        case "?": help.current?.showModal(); break;
        case "n": document.getElementById("claim-next")?.click(); break;
        case "j": case "k": {
          const items = [...document.querySelectorAll<HTMLElement>("[data-evidence]")];
          const at = items.indexOf(document.activeElement as HTMLElement);
          const next = event.key.toLowerCase() === "j" ? Math.min(at + 1, items.length - 1) : Math.max(at - 1, 0);
          items[next]?.focus();
          break;
        }
        case "c": document.querySelector<HTMLElement>("#next-step :is(input, textarea, select, button)")?.focus(); break;
        case "g": if (inCase) jump("flow", "overview"); break;
        case "t": if (inCase) router.push(`${pathname}?tab=timeline`); break;
        default: return;
      }
      event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pathname, router]);

  return (
    <>
      <button type="button" className={buttonClass.secondary} aria-label="Phím tắt" title="Phím tắt" onClick={() => help.current?.showModal()}>?</button>
      <dialog ref={help} aria-label="Phím tắt" className="m-auto w-[min(420px,92vw)] rounded-lg border border-line bg-card p-4 text-ink">
        <h2 className="mb-3 text-[15px] font-semibold">Phím tắt</h2>
        <dl className="mb-4 grid grid-cols-[70px_1fr] gap-y-2 text-[13px]">
          {KEYS.map(([key, what]) => (
            <div key={key} className="contents"><dt><kbd className="rounded border border-line-strong px-1.5">{key}</kbd></dt><dd>{what}</dd></div>
          ))}
        </dl>
        <form method="dialog"><button className={buttonClass.secondary}>Đóng</button></form>
      </dialog>
    </>
  );
}
