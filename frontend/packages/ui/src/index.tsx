import type { ReactNode } from "react";

const button = "inline-flex items-center justify-center gap-2 rounded-md px-3 py-1.5 text-[13px] font-medium whitespace-nowrap disabled:opacity-50 disabled:cursor-not-allowed";
export const buttonClass = {
  primary: `${button} bg-accent-solid text-white hover:brightness-90`,
  secondary: `${button} border border-line-strong bg-card hover:bg-soft`,
  danger: `${button} border border-crit text-crit bg-card hover:bg-crit-soft`,
};
export const fieldClass = "w-full rounded-md border border-line-strong bg-card px-2.5 py-1.5";
export const linkClass = "text-accent hover:underline";

const TONES = {
  neutral: "bg-soft text-muted",
  accent: "bg-accent-soft text-accent",
  ok: "bg-ok-soft text-ok",
  warn: "bg-warn-soft text-warn",
  crit: "bg-crit-soft text-crit",
  ai: "bg-ai-soft text-ai",
};
export type Tone = keyof typeof TONES;

export function Badge({ tone = "neutral", title, children }: { tone?: Tone; title?: string; children: ReactNode }) {
  return (
    <span title={title} className={`inline-block rounded px-1.5 py-px text-xs font-medium whitespace-nowrap ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export function Card({ title, aside, id, children, flush = false }: {
  title?: ReactNode;
  aside?: ReactNode;
  id?: string;
  children: ReactNode;
  /** For a table that reaches the card's edges. */
  flush?: boolean;
}) {
  return (
    <section id={id} className="mb-3.5 scroll-mt-4 overflow-hidden rounded-lg border border-line bg-card">
      {title ? (
        <header className="flex flex-wrap items-center gap-2 border-b border-line px-3.5 py-2.5">
          <h2 className="text-[15px] font-semibold">{title}</h2>
          <div className="ml-auto flex items-center gap-2 text-[13px] text-muted">{aside}</div>
        </header>
      ) : null}
      <div className={flush ? "overflow-x-auto" : "px-3.5 py-3"}>{children}</div>
    </section>
  );
}

export function Notice({ tone = "neutral", title, role, children }: {
  tone?: Tone;
  title?: string;
  role?: "alert" | "status";
  children?: ReactNode;
}) {
  return (
    <div role={role} className={`mb-3 rounded-md px-3 py-2.5 text-[13px] ${TONES[tone]}`}>
      {title ? <p className="font-semibold">{title}</p> : null}
      {children}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="px-4 py-10 text-center">
      <p className="font-medium">{title}</p>
      {children ? <div className="mt-1 text-[13px] text-muted">{children}</div> : null}
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="mb-3 block">
      <span className="mb-1 block text-[13px] font-medium">{label}</span>
      {children}
      {hint ? <span className="mt-1 block text-xs text-muted">{hint}</span> : null}
    </label>
  );
}

export function Facts({ rows }: { rows: Array<[string, ReactNode]> }) {
  return (
    <dl className="grid grid-cols-[minmax(110px,150px)_1fr] gap-x-3 gap-y-1.5 text-[13px]">
      {rows.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-muted">{name}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
