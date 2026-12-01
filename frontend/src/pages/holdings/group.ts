import type { ClassWeight, Holding } from "../../api/client";
import { assetClassLabel } from "../../lib/labels";
import { compareDecimal } from "../../lib/money";

export interface HoldingGroup {
  assetClass: string;
  label: string;
  marketValue: string | null;
  weightPct: string | null;
  rows: Holding[];
}

export function groupHoldings(holdings: Holding[], classes: ClassWeight[]): HoldingGroup[] {
  const byClass = new Map<string, Holding[]>();
  for (const h of holdings) byClass.set(h.asset_class, [...(byClass.get(h.asset_class) ?? []), h]);

  const groups: HoldingGroup[] = [];
  for (const c of classes) {
    const rows = byClass.get(c.asset_class);
    if (!rows) continue;
    groups.push({ assetClass: c.asset_class, label: assetClassLabel(c.asset_class),
                  marketValue: c.market_value, weightPct: c.weight_pct, rows });
    byClass.delete(c.asset_class);
  }
  for (const cls of [...byClass.keys()].sort()) {
    groups.push({ assetClass: cls, label: assetClassLabel(cls), marketValue: null, weightPct: null,
                  rows: byClass.get(cls)! });
  }
  return groups;
}

export type SortKey = "instrument_name" | "account_name" | "quantity" | "avg_cost" | "price"
  | "market_value" | "unrealized_gain" | "unrealized_gain_pct" | "day_change_pct";

const TEXT_KEYS = new Set<SortKey>(["instrument_name", "account_name"]);

export function sortRows(rows: Holding[], key: SortKey, dir: "asc" | "desc"): Holding[] {
  const sign = dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const x = a[key];
    const y = b[key];
    if (x == null && y == null) return 0;
    if (x == null) return 1;   // missing values last, whichever direction
    if (y == null) return -1;
    const order = TEXT_KEYS.has(key) ? String(x).localeCompare(String(y)) : compareDecimal(String(x), String(y));
    return sign * order;
  });
}
