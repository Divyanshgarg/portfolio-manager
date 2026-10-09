import { describe, expect, it } from "vitest";
import type { Holding } from "../../src/api/client";
import { groupHoldings, sortRows } from "../../src/pages/holdings/group";
import * as f from "../msw/fixtures";

const unpricedGold: Holding = {
  ...f.holdings[0], instrument_id: "GOLDBEES", instrument_name: "Gold BeES", asset_class: "GOLD",
  price: null, price_date: null, market_value: null, unrealized_gain: null,
  unrealized_gain_pct: null, weight_pct: null,
};

describe("groupHoldings", () => {
  it("follows the summary's class order and carries its subtotals", () => {
    const groups = groupHoldings(f.holdings, f.summary.by_asset_class);

    expect(groups.map((g) => [g.label, g.marketValue, g.weightPct, g.rows.map((r) => r.instrument_id)]))
      .toEqual([
        ["Equity", "483090.00", "78.20", ["INFY", "HDFCBANK"]],
        ["Hybrid", "134701.59", "21.80", ["HDFCFLEXI"]],
      ]);
  });

  it("puts a class with only unpriced holdings last, without a subtotal", () => {
    const groups = groupHoldings([...f.holdings, unpricedGold], f.summary.by_asset_class);

    expect(groups.at(-1)).toMatchObject({ label: "Gold", marketValue: null, weightPct: null });
  });
});

describe("sortRows", () => {
  const rows = [...f.holdings, unpricedGold];

  it("sorts numbers by value, not text", () => {
    expect(sortRows(rows, "unrealized_gain_pct", "asc").map((r) => r.instrument_id))
      .toEqual(["HDFCBANK", "HDFCFLEXI", "INFY", "GOLDBEES"]);
  });

  it("compares numeric columns as numbers even when the text order differs", () => {
    const [a, b] = f.holdings;
    const small = { ...a, instrument_id: "SMALL", market_value: "9000.00", quantity: "240.0000" };
    const big = { ...b, instrument_id: "BIG", market_value: "10000.00", quantity: "1000.0000" };

    expect(sortRows([big, small], "market_value", "asc").map((r) => r.instrument_id)).toEqual(["SMALL", "BIG"]);
    expect(sortRows([big, small], "market_value", "desc").map((r) => r.instrument_id)).toEqual(["BIG", "SMALL"]);
    expect(sortRows([big, small], "quantity", "asc").map((r) => r.instrument_id)).toEqual(["SMALL", "BIG"]);
  });

  it("keeps missing values last in both directions", () => {
    expect(sortRows(rows, "market_value", "desc").map((r) => r.instrument_id))
      .toEqual(["INFY", "HDFCBANK", "HDFCFLEXI", "GOLDBEES"]);
    expect(sortRows(rows, "market_value", "asc").at(-1)?.instrument_id).toBe("GOLDBEES");
  });

  it("sorts names alphabetically", () => {
    expect(sortRows(f.holdings, "instrument_name", "asc").map((r) => r.instrument_name))
      .toEqual(["HDFC Bank", "HDFC Flexi Cap Fund - Direct Growth", "Infosys"]);
  });

  it("does not mutate its input", () => {
    const before = rows.map((r) => r.instrument_id);
    sortRows(rows, "quantity", "desc");
    expect(rows.map((r) => r.instrument_id)).toEqual(before);
  });
});
