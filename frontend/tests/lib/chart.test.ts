import { act, renderHook, waitFor } from "@testing-library/react";
import { chartColors, useChartColors } from "../../src/lib/chartColors";
import { describe, expect, it } from "vitest";
import { compactINR, placeMarkers, priceTick, toSlices, toValueSeries, tradeMarkers } from "../../src/lib/chart";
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
      { id: "t-buy", date: "2023-08-08", price: 1649.9, kind: "BUY", quantity: "180.0000" },
      { id: "t-sell", date: "2025-08-01", price: 2012.2, kind: "SELL", quantity: "300.0000" },
    ]);
  });

  it("includes a trade dated exactly on the window start", () => {
    const txns = [{ ...f.transactions[2], id: "edge", trade_date: "2023-08-08" }];

    expect(tradeMarkers(txns, "2023-08-08").map((m) => m.date)).toEqual(["2023-08-08"]);
    expect(tradeMarkers(txns, "2023-08-09")).toEqual([]);
  });

  describe("placeMarkers", () => {
    const series = [
      { date: "2026-10-05", close: 730.1, closeText: "730.1000" },
      { date: "2026-10-07", close: 737.25, closeText: "737.2500" },
    ];
    const marker = (date: string) => ({ id: `m-${date}`, date, price: 1, kind: "BUY" as const, quantity: "1" });

    it("snaps a trade on a day without a price to the previous price date", () => {
      expect(placeMarkers([marker("2026-10-06")], series).map((m) => m.date)).toEqual(["2026-10-05"]);
      expect(placeMarkers([marker("2026-12-01")], series).map((m) => m.date)).toEqual(["2026-10-07"]);
    });

    it("drops a trade older than the first price", () => {
      expect(placeMarkers([marker("2026-10-04")], series)).toEqual([]);
      expect(placeMarkers([marker("2026-10-04")], [])).toEqual([]);
    });

    it("leaves a trade on a price date where it is", () => {
      const m = marker("2026-10-07");
      expect(placeMarkers([m], series)).toEqual([m]);
    });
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

  it.each([
    [1000, "₹1,000"],
    [1010, "₹1,010"],
    [1020.5, "₹1,020.5"],
    [10.25, "₹10.25"],
    [125000, "₹1,25,000"],
  ])("priceTick(%s) is %s, so close prices get distinct axis labels", (n, expected) => {
    expect(priceTick(n)).toBe(expected);
  });
});

describe("chartColors", () => {
  it("reads CSS variables from the document root", () => {
    const vars = { "--line": "#eeeeee", "--muted": "#666666", "--accent": "#2f6db8", "--gain": "#15803d", "--loss": "#dc2626", "--surface": "#ffffff" };
    for (const [k, v] of Object.entries(vars)) document.documentElement.style.setProperty(k, v);
    const c = chartColors();
    expect(c).toMatchObject({ grid: "#eeeeee", axis: "#666666", line: "#2f6db8", accent: "#2f6db8", gain: "#15803d", loss: "#dc2626" });
    expect(c.series.length).toBeGreaterThanOrEqual(5);
    expect(c.series[0]).toBe("#2f6db8");
    expect(c.series.length).toBeGreaterThanOrEqual(7);
    expect(new Set(c.series).size).toBe(c.series.length);
    for (const s of c.series) expect(s).toMatch(/^#[0-9a-f]{6}$/i);
    for (const k of Object.keys(vars)) document.documentElement.style.removeProperty(k);
  });

  it("re-reads when the theme class on <html> changes", async () => {
    const root = document.documentElement;
    root.style.setProperty("--accent", "#111111");
    const { result } = renderHook(() => useChartColors());
    expect(result.current.accent).toBe("#111111");
    root.style.setProperty("--accent", "#222222");
    await act(async () => { root.classList.add("dark"); });
    await waitFor(() => expect(result.current.accent).toBe("#222222"));
    root.classList.remove("dark");
    root.style.removeProperty("--accent");
  });
});
