import type { FetchReport, Summary } from "../../api/client";
import { formatDate } from "../../lib/dates";

export function freshnessParts(s: Summary): { headline: string; warnings: string[] } {
  const headline = s.latest_price_date
    ? `Prices as of ${formatDate(s.latest_price_date)}`
    : "No prices yet";
  const warnings: string[] = [];
  if (s.stale) warnings.push(`${s.stale} stale`);
  if (s.adjusted) warnings.push(`${s.adjusted} adjusted`);
  if (s.unpriced) warnings.push(`${s.unpriced} unpriced`);
  return { headline, warnings };
}

/** `names` maps instrument id to name; an id it lacks is shown as is. */
export function fetchOutcome(
  r: FetchReport, names: Record<string, string> = {},
): { tone: "ok" | "warning"; text: string; problems: string[] } {
  const n = r.prices_written;
  const named = (id: string) => names[id] ?? id;
  const problems = [
    ...r.failures,
    ...r.warnings,
    ...r.unmatched.map((id) => `No price found for ${named(id)}`),
    ...r.unroutable.map((id) => `No price source for ${named(id)}`),
  ];
  return { tone: problems.length ? "warning" : "ok", text: `Stored ${n} price${n === 1 ? "" : "s"}`, problems };
}
