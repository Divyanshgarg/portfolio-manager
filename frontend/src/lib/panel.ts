import type { Holding } from "../api/client";
import { compareDecimal } from "./money";

export type PanelSort = "name" | "value" | "day";

export interface PanelRow {
  instrument_id: string;
  name: string;
  holdings: { account_name: string; quantity: string }[];
  /** The largest account row's value; used for ordering only, never displayed. */
  market_value: string | null;
  price: string | null;
  price_date: string | null;
  day_change_pct: string | null;
  stale: boolean;
}

/** One row per instrument, merged across accounts. No quantity is summed here. */
export function mergeByInstrument(holdings: Holding[]): PanelRow[] {
  const rows = new Map<string, PanelRow>();
  for (const h of holdings) {
    const row = rows.get(h.instrument_id);
    if (!row) {
      rows.set(h.instrument_id, {
        instrument_id: h.instrument_id, name: h.instrument_name,
        holdings: [{ account_name: h.account_name, quantity: h.quantity }],
        market_value: h.market_value, price: h.price, price_date: h.price_date,
        day_change_pct: h.day_change_pct, stale: h.stale,
      });
      continue;
    }
    row.holdings.push({ account_name: h.account_name, quantity: h.quantity });
    if (row.market_value === null || (h.market_value !== null && compareDecimal(h.market_value, row.market_value) > 0)) {
      row.market_value = h.market_value;
    }
    if (row.price === null) { row.price = h.price; row.price_date = h.price_date; }
    if (row.day_change_pct === null) row.day_change_pct = h.day_change_pct;
    row.stale ||= h.stale;
  }
  return [...rows.values()];
}

const desc = (key: "market_value" | "day_change_pct") => (a: PanelRow, b: PanelRow) => {
  const x = a[key], y = b[key];
  if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;   // nulls last
  return compareDecimal(y, x);
};

export function sortRows(rows: PanelRow[], mode: PanelSort): PanelRow[] {
  const byName = (a: PanelRow, b: PanelRow) => a.name.localeCompare(b.name);
  const primary = mode === "name" ? byName : desc(mode === "value" ? "market_value" : "day_change_pct");
  return [...rows].sort((a, b) => primary(a, b) || byName(a, b));
}

const SORT_KEY = "ledger.panelSort";

export function readPanelSort(): PanelSort {
  try {
    const v = localStorage.getItem(SORT_KEY);
    if (v === "name" || v === "value" || v === "day") return v;
  } catch { /* storage unavailable */ }
  return "value";
}

export function writePanelSort(mode: PanelSort): void {
  try { localStorage.setItem(SORT_KEY, mode); } catch { /* storage unavailable */ }
}

export const matches = (q: string, ...fields: (string | null | undefined)[]) =>
  fields.some((f) => f?.toLowerCase().includes(q));
