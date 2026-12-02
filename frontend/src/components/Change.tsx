import { DASH, formatINR, formatPct, formatPoints, formatPrice, signOf } from "../lib/money";

/** A signed, coloured change figure, optionally with its percentage. */
export function Change({ value, pct, kind = "money" }:
  { value: string | null; pct?: string | null; kind?: "money" | "price" | "points" }) {
  if (value === null) return <span className="tabular-nums text-muted">{DASH}</span>;
  const sign = signOf(value);
  const tone = sign > 0 ? "text-gain" : sign < 0 ? "text-loss" : "text-muted";
  const amount = kind === "price" ? formatPrice(value)
    : kind === "points" ? formatPoints(value, { signed: true })
    : formatINR(value, { signed: true });
  return (
    <span className={`tabular-nums ${tone}`}>
      {amount}{pct != null && ` (${formatPct(pct, { signed: true })})`}
    </span>
  );
}
