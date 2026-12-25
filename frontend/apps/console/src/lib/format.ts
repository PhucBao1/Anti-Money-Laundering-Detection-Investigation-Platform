/** Numbers, money and times as the console writes them. Times are Vietnamese. */

const CODES: Record<string, string> = {
  "US Dollar": "USD", Euro: "EUR", Yuan: "CNY", Yen: "JPY", "UK Pound": "GBP", Rupee: "INR",
  Ruble: "RUB", "Swiss Franc": "CHF", "Australian Dollar": "AUD", "Canadian Dollar": "CAD",
  "Mexican Peso": "MXN", "Brazil Real": "BRL", "Saudi Riyal": "SAR", Shekel: "ILS", Bitcoin: "BTC",
};
const TIME_ZONE = "Asia/Ho_Chi_Minh";

export function currencyCode(name: string | null | undefined): string {
  return name ? (CODES[name] ?? name) : "";
}

export function money(amount: number | null | undefined, currency?: string | null): string {
  if (amount == null) return "không rõ số tiền";
  const digits = currency === "Bitcoin" ? 6 : 2;
  const text = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: digits }).format(amount);
  return `${text} ${currencyCode(currency)}`.trim();
}

/** For a chart label: 1,2 tr instead of 1.234.567. */
export function shortMoney(amount: number, currency?: string | null): string {
  const units: Array<[number, string]> = [[1e9, " tỷ"], [1e6, " tr"], [1e3, " nghìn"]];
  const [size, unit] = units.find(([size]) => Math.abs(amount) >= size) ?? [1, ""];
  const text = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: size === 1 ? 2 : 1 }).format(amount / size);
  return `${text}${unit} ${currencyCode(currency)}`.trim();
}

export function moneyList(amounts: Record<string, number>): string {
  const parts = Object.entries(amounts).sort(([, a], [, b]) => b - a).map(([name, sum]) => money(sum, name));
  return parts.join(" + ") || "không rõ số tiền";
}

export function number(value: number): string {
  return new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(value);
}

export function percent(share: number, digits = 1): string {
  return `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: digits }).format(share * 100)}%`;
}

export function dateTime(iso: string): string {
  return new Intl.DateTimeFormat("vi-VN", {
    timeZone: TIME_ZONE, day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
  }).format(new Date(iso));
}

export function day(iso: string): string {
  return new Intl.DateTimeFormat("vi-VN", { timeZone: TIME_ZONE, day: "2-digit", month: "2-digit" }).format(new Date(iso));
}

export function timeLeft(iso: string, now = Date.now()): string {
  const minutes = Math.round((new Date(iso).getTime() - now) / 60_000);
  const size = Math.abs(minutes);
  const text = size < 60 ? `${size} phút` : size < 48 * 60 ? `${Math.floor(size / 60)} giờ` : `${Math.floor(size / 1440)} ngày`;
  return minutes < 0 ? `Quá hạn ${text}` : `Còn ${text}`;
}

export function hoursLeft(iso: string, now = Date.now()): number {
  return (new Date(iso).getTime() - now) / 3_600_000;
}

/** Value for <input type="datetime-local"> in Vietnamese time, whatever zone the machine is in. */
export function toLocalInput(iso: string): string {
  return new Date(new Date(iso).getTime() + 7 * 3_600_000).toISOString().slice(0, 16);
}

export function fromLocalInput(value: string): string {
  return `${value}:00+07:00`;
}

/** "19337_80D637EE0" becomes "19337 ••••7EE0": enough to tell accounts apart, not to copy one. */
export function maskAccount(node: string): string {
  const [bank = "", account = ""] = node.split("_");
  return `${bank.replace(/^0+(?=\d)/, "")} ••••${account.slice(-4)}`;
}

export function fullAccount(node: string): string {
  const [bank = "", account = ""] = node.split("_");
  return `${bank.replace(/^0+(?=\d)/, "")} ${account}`;
}

/** Transfers write bank 020 where the customer file writes 20. */
export function canonicalAccount(node: string): string {
  return node.replace(/^0+(?=\d)/, "");
}
