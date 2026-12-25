"use client";

import { linkClass } from "@fincrime/ui";
import { useEffect, useMemo, useRef, useState } from "react";

import { layoutFlow, OTHER_BANKS, type FlowRow, type FlowTransfer } from "@/lib/flow";
import { canonicalAccount, dateTime, day, maskAccount, moneyList, shortMoney } from "@/lib/format";

const LABEL = 178;
const ROW = 34;
const TOP = 34;

function rowLabel(row: FlowRow): string {
  if (!row.folded) return maskAccount(row.accounts[0]!);
  const count = `${row.accounts.length} tài khoản`;
  return row.id === OTHER_BANKS ? `${count}, ngân hàng khác` : `${row.bank} · ${count}`;
}

/** Rows are accounts, time runs left to right, and each arrow is a transfer. */
export function MoneyFlow({ transfers, centre }: { transfers: FlowTransfer[]; centre?: string }) {
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const [picked, setPicked] = useState<string | null>(null);
  const { rows, arrows, hidden } = useMemo(() => layoutFlow(transfers, expanded), [transfers, expanded]);
  const scroller = useRef<HTMLDivElement>(null);
  // Narrow enough for a ring of thirteen to be seen whole.
  const step = arrows.length > 60 ? 26 : Math.min(74, Math.max(32, Math.floor(430 / Math.max(arrows.length, 1))));
  const first = arrows.findIndex((arrow) => arrow.flagged);
  useEffect(() => {
    // An account's history is wide: start at the alert, not at the oldest transfer.
    scroller.current?.scrollTo({ left: Math.max(0, (first - 2) * step) });
  }, [first, step]);
  if (transfers.length === 0) return <p className="text-muted">Chưa có giao dịch nào để vẽ.</p>;

  const width = arrows.length * step + 80;
  const height = TOP + rows.length * ROW + 8;
  const y = (row: number) => TOP + row * ROW + ROW / 2;
  const x = (column: number) => column * step + step / 2;
  // An amount is written only where the next arrows do not cross it.
  const middle = (i: number) => (y(arrows[i]!.from) + y(arrows[i]!.to)) / 2;
  const roomFor = (i: number) => arrows.slice(i + 1, i + 1 + Math.ceil(80 / step)).every((next) => {
    const [top, bottom] = [Math.min(y(next.from), y(next.to)), Math.max(y(next.from), y(next.to))];
    return middle(i) < top - 6 || middle(i) > bottom + 6;
  });
  const active = arrows.find((arrow) => arrow.key === picked);
  // Alternating shades, one per bank.
  const banks = rows.map((row) => row.bank).filter((bank, i, all) => i === 0 || bank !== all[i - 1]);
  const shade = (row: FlowRow) => (banks.indexOf(row.bank) % 2 ? "fill-soft" : "fill-card");

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
        <span className="inline-flex items-center gap-1.5"><i className="inline-block h-[3px] w-5 bg-crit" />Nằm trong cảnh báo</span>
        <span className="inline-flex items-center gap-1.5"><i className="inline-block h-[2px] w-5 bg-line-strong" />Giao dịch khác</span>
        <span>Thời gian chạy từ trái sang phải. Khoảng cách không theo tỷ lệ.</span>
      </div>
      <div className="flex">
        {/* Outside the scrolling part, so the names stay in view. */}
        <svg width={LABEL} height={height} className="shrink-0" aria-hidden>
          {rows.map((row, i) => {
            const isCentre = !!centre && !row.folded && row.accounts[0] === canonicalAccount(centre);
            return (
              <g key={row.id}>
                <rect y={TOP + i * ROW} width={LABEL} height={ROW} className={shade(row)} />
                <text x={10} y={y(i) + 4} className={`fill-ink text-[12px] ${row.flagged || isCentre ? "font-semibold" : ""}`}>{rowLabel(row)}</text>
              </g>
            );
          })}
        </svg>
        <div ref={scroller} className="min-w-0 flex-1 overflow-x-auto" tabIndex={0} role="group" aria-label="Sơ đồ dòng tiền, cuộn ngang được">
        <svg width={width} height={height} className="min-w-full" role="img" aria-label={`Dòng tiền gồm ${transfers.length} giao dịch giữa ${rows.length} dòng. Bảng bên dưới có cùng nội dung.`}>
          {rows.map((row, i) => (
            <g key={row.id}>
              <rect y={TOP + i * ROW} width="100%" height={ROW} className={shade(row)} />
              <line x1={0} x2="100%" y1={y(i)} y2={y(i)} className="stroke-line" />
            </g>
          ))}
          {arrows.map((arrow, i) => {
            const newDay = i === 0 || day(arrow.at) !== day(arrows[i - 1]!.at);
            const [from, to] = [y(arrow.from), y(arrow.to)];
            const colour = arrow.flagged ? "stroke-crit fill-crit" : "stroke-line-strong fill-line-strong";
            const down = to >= from;
            const dim = active && active !== arrow ? "opacity-30" : "";
            const [currency, total] = Object.entries(arrow.totals).sort(([, a], [, b]) => b - a)[0]!;
            return (
              <g key={arrow.key} className={dim} onMouseEnter={() => setPicked(arrow.key)} onMouseLeave={() => setPicked(null)}>
                {newDay ? (
                  <>
                    <line x1={x(i) - step / 2} x2={x(i) - step / 2} y1={18} y2={height} className="stroke-line-strong" strokeDasharray="2 4" />
                    <text x={x(i) - step / 2 + 4} y={14} className="fill-muted text-[11px]">{day(arrow.at)}</text>
                  </>
                ) : null}
                <rect x={x(i) - step / 2} y={TOP} width={step} height={height - TOP} fill="transparent" />
                {arrow.from === arrow.to ? (
                  <circle cx={x(i)} cy={from} r={6} fill="none" strokeWidth={2} className={arrow.flagged ? "stroke-crit" : "stroke-line-strong"} />
                ) : (
                  <>
                    <circle cx={x(i)} cy={from} r={3.5} className={colour} />
                    <line x1={x(i)} x2={x(i)} y1={from} y2={to - (down ? 7 : -7)} strokeWidth={arrow.flagged ? 2.5 : 1.5} className={colour} />
                    <path d={`M ${x(i) - 5} ${to - (down ? 8 : -8)} h 10 l -5 ${down ? 8 : -8} z`} className={colour} />
                  </>
                )}
                {arrow.from !== arrow.to && arrows.length <= 60 && roomFor(i) ? (
                  <text x={i === arrows.length - 1 ? x(i) - 7 : x(i) + 7} textAnchor={i === arrows.length - 1 ? "end" : "start"} y={middle(i) + 4} className="fill-ink stroke-card text-[11px]" strokeWidth={3} paintOrder="stroke">
                    {arrow.count > 1 ? `${arrow.count} lần` : shortMoney(total, currency)}
                  </text>
                ) : null}
              </g>
            );
          })}
        </svg>
        </div>
      </div>
      <p className="mt-2 min-h-[1.5em] text-[13px]" aria-hidden>
        {active
          ? `${dateTime(active.at)} · ${rowLabel(rows[active.from]!)} → ${rowLabel(rows[active.to]!)} · ` +
            `${active.count > 1 ? `${active.count} lần, ` : ""}${moneyList(active.totals)}`
          : "Rê chuột lên một mũi tên để xem chi tiết."}
      </p>
      <div className="flex flex-wrap gap-3 text-[13px]">
        {rows.filter((row) => row.folded).map((row) => (
          <button key={row.id} type="button" className={linkClass} onClick={() => setExpanded(new Set([...expanded, row.id]))}>
            Mở {rowLabel(row)}
          </button>
        ))}
        {expanded.size > 0 ? <button type="button" className={linkClass} onClick={() => setExpanded(new Set())}>Gom lại</button> : null}
        {hidden > 0 ? <span className="text-muted">{hidden} giao dịch giữa các tài khoản đang gom không vẽ ra.</span> : null}
      </div>
    </div>
  );
}

