import { Account } from "@/components/account";
import { dateTime, money } from "@/lib/format";
import type { FlowTransfer } from "@/lib/flow";
import { PAYMENT } from "@/lib/text";

type Row = FlowTransfer & { method?: string | null };

export function TransferTable({ transfers, marked, caseId, caption }: {
  transfers: Row[];
  marked?: ReadonlySet<string>;
  caseId?: string;
  caption: string;
}) {
  const methods = transfers.some((t) => t.method);
  return (
    <div className="max-h-[560px] overflow-auto" tabIndex={0} role="group" aria-label={caption}>
      <table className="data-table">
        <caption className="sr-only">{caption}</caption>
        <thead><tr><th>Lúc</th><th>Từ</th><th>Tới</th><th className="num">Số tiền</th>{methods ? <th>Cách chuyển</th> : null}</tr></thead>
        <tbody>
          {transfers.map((t) => (
            <tr key={t.id} data-marked={marked?.has(t.id) ?? false} data-evidence tabIndex={-1}>
              <td className="whitespace-nowrap" title={`${t.at} (UTC)`}>{dateTime(t.at)}</td>
              <td><Account node={t.from} caseId={caseId} /></td>
              <td><Account node={t.to} caseId={caseId} /></td>
              <td className="num">{money(t.amount, t.currency)}</td>
              {methods ? <td>{t.method ? (PAYMENT[t.method] ?? t.method) : ""}</td> : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
