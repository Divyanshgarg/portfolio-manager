import { describe, expect, it } from "vitest";
import { compactINR, toSlices, toValueSeries, tradeMarkers } from "../../src/lib/chart";
import * as f from "../msw/fixtures";

describe("chart transforms", () => {
  it("turns the valuation series into numbers, keeping the original text", () => {
    expect(toValueSeries(f.valuations)[1]).toEqual({
      date: "2026-10-06", value: 617791.59, cost: 460172.58, unpriced: 0,
      valueText: "617791.59", costText: "460172.58",
    });
  });

  it("leaves the value empty on a day when no holding has a price", () => {
    const day = { ...f.valuations[0], market_value: "0.00", positions: 3, unpriced: 3 };

    expect(toValueSeries([day])[0]).toMatchObject({ value: null, valueText: "0.00", unpriced: 3, cost: 460172.58 });
  });

  it("keeps a numeric value, and the unpriced count, when only some holdings are unpriced", () => {
    const day = { ...f.valuations[0], market_value: "483588.00", positions: 3, unpriced: 1 };

    expect(toValueSeries([day])[0]).toMatchObject({ value: 483588, unpriced: 1 });
  });

  it("treats a day with no positions as a real zero, not a missing price", () => {
    const day = { ...f.valuations[0], market_value: "0.00", positions: 0, unpriced: 0 };

    expect(toValueSeries([day])[0].value).toBe(0);
  });

  it("marks live buys and sells only, oldest first, within the window", () => {
    const txns = [
      ...f.transactions,
      { ...f.transactions[2], id: "old", trade_date: "2020-01-01" },
      { ...f.transactions[2], id: "gone", trade_date: "2024-01-01", reversed_by: "m" },
      { ...f.transactions[2], id: "m", trade_date: "2024-01-01", reverses_txn_id: "gone" },
    ];

    expect(tradeMarkers(txns, "2021-01-01")).toEqual([
      { date: "2023-08-08", price: 1649.9, kind: "BUY", quantity: "180.0000" },
      { date: "2025-08-01", price: 2012.2, kind: "SELL", quantity: "300.0000" },
    ]);
  });

  it("includes a trade dated exactly on the window start", () => {
    const txns = [{ ...f.transactions[2], id: "edge", trade_date: "2023-08-08" }];

    expect(tradeMarkers(txns, "2023-08-08").map((m) => m.date)).toEqual(["2023-08-08"]);
    expect(tradeMarkers(txns, "2023-08-09")).toEqual([]);
  });

  it("labels allocation slices", () => {
    expect(toSlices(f.summary.by_asset_class)).toEqual([
      { key: "EQUITY", name: "Equity", value: 483090 },
      { key: "HYBRID", name: "Hybrid", value: 134701.59 },
    ]);
  });

  it.each([
    [617791.59, "₹6.18L"],
    [12500000, "₹1.25Cr"],
    [10000000, "₹1.00Cr"],
    [1500, "₹1.5K"],
    [999, "₹999"],
    [-250000, "-₹2.50L"],
    [0, "₹0"],
  ])("compactINR(%s) is %s", (n, expected) => {
    expect(compactINR(n)).toBe(expected);
  });
});
