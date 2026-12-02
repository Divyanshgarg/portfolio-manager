import { describe, expect, it } from "vitest";
import { mergeByInstrument, sortRows } from "../../src/lib/panel";
import type { Holding } from "../../src/api/client";

const row = (o: Partial<Holding>): Holding => ({
  account_id: "ZERODHA", account_name: "Zerodha", instrument_id: "X", instrument_name: "X",
  asset_class: "EQUITY", quantity: "1.0000", cost_basis: "1.00", price: "10.0000",
  price_date: "2026-10-06", price_adjusted: false, market_value: "10.00", stale: false,
  unrealized_gain: null, unrealized_gain_pct: null, weight_pct: null,
  prev_close: null, day_change: null, day_change_pct: null, avg_cost: null, ...o,
});

describe("mergeByInstrument", () => {
  it("merges two PPFAS folios into one row", () => {
    const rows = mergeByInstrument([
      row({ instrument_id: "PPFAS", instrument_name: "PPFAS Flexi", account_id: "GROWW", account_name: "Groww",
            quantity: "2210.0000", market_value: "50000.00", day_change_pct: "0.30", stale: true }),
      row({ instrument_id: "PPFAS", instrument_name: "PPFAS Flexi", account_id: "ZERODHA", account_name: "Zerodha",
            quantity: "40.0000", market_value: "900.00", price: null, price_date: null, day_change_pct: null }),
      row({ instrument_id: "HDFCBANK", instrument_name: "HDFC Bank" }),
    ]);
    expect(rows).toHaveLength(2);
    const p = rows.find((r) => r.instrument_id === "PPFAS")!;
    expect(p.holdings).toEqual([
      { account_name: "Groww", quantity: "2210.0000" },
      { account_name: "Zerodha", quantity: "40.0000" },
    ]);
    expect(p.market_value).toBe("50000.00");
    expect(p.price).toBe("10.0000");
    expect(p.day_change_pct).toBe("0.30");
    expect(p.stale).toBe(true);
  });
});

describe("sortRows", () => {
  const rows = mergeByInstrument([
    row({ instrument_id: "A", instrument_name: "Alpha", day_change_pct: null, market_value: "5.00" }),
    row({ instrument_id: "B", instrument_name: "Beta", day_change_pct: "-1.20", market_value: "900.00" }),
    row({ instrument_id: "C", instrument_name: "Gamma", day_change_pct: "0.80", market_value: null }),
  ]);
  const ids = (m: "name" | "value" | "day") => sortRows(rows, m).map((r) => r.instrument_id);

  it("sorts by day change with nulls last", () => expect(ids("day")).toEqual(["C", "B", "A"]));
  it("sorts by value with nulls last", () => expect(ids("value")).toEqual(["B", "A", "C"]));
  it("sorts by name", () => expect(ids("name")).toEqual(["A", "B", "C"]));
});
