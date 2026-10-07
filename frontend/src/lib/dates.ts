/** Dates are ISO `YYYY-MM-DD` strings, handled as text so no time zone can shift them. */

export type Range = "1M" | "3M" | "6M" | "1Y" | "3Y" | "5Y" | "ALL";
export const RANGES: readonly Range[] = ["1M", "3M", "6M", "1Y", "3Y", "5Y", "ALL"];
export const ALL_START = "2000-01-01";

const MONTHS_BACK: Record<Exclude<Range, "ALL">, number> = {
  "1M": 1, "3M": 3, "6M": 6, "1Y": 12, "3Y": 36, "5Y": 60,
};
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const ISO = /^(\d{4})-(\d{2})-(\d{2})$/;

const pad = (n: number) => String(n).padStart(2, "0");

function parts(iso: string): [number, number, number] {
  const m = ISO.exec(iso);
  if (!m) throw new Error(`not an ISO date: ${JSON.stringify(iso)}`);
  return [parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10)];
}

function daysInMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

/** The same day `range` earlier, clamped to the month's last day (31 Mar − 1M = 28 Feb). */
export function rangeStart(range: Range, today: string): string {
  if (range === "ALL") return ALL_START;
  const [y, m, d] = parts(today);
  const total = y * 12 + (m - 1) - MONTHS_BACK[range];
  const year = Math.floor(total / 12);
  const month = (total % 12) + 1;
  return `${year}-${pad(month)}-${pad(Math.min(d, daysInMonth(year, month)))}`;
}

export function formatDate(iso: string | null | undefined): string {
  if (iso == null) return "—";
  const [y, m, d] = parts(iso);
  return `${pad(d)} ${MONTH_NAMES[m - 1]} ${y}`;
}

/** Today's date in India as YYYY-MM-DD ("en-CA" formats dates that way). */
export function todayInIndia(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(now);
}
