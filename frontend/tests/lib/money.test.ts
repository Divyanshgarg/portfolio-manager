import { describe, expect, it } from "vitest";
import { compareDecimal, DASH, formatINR, formatPct, formatPrice, formatQty, signOf } from "../../src/lib/money";

describe("formatINR", () => {
  it.each([
    ["617791.59", "₹6,17,791.59"],
    ["1234567.8", "₹12,34,567.80"],
    ["100", "₹100.00"],
    ["999.99", "₹999.99"],
    ["1000", "₹1,000.00"],
    ["100000", "₹1,00,000.00"],
    ["12345678901234567.89", "₹12,34,56,78,90,12,34,567.89"],
    ["0.5", "₹0.50"],
    ["999.995", "₹1,000.00"],
    ["2.345", "₹2.35"],
    ["2.344", "₹2.34"],
    ["-1300.00", "-₹1,300.00"],
    ["-0.005", "-₹0.01"],
    ["-0.004", "₹0.00"],
    ["0", "₹0.00"],
  ])("%s → %s", (input, expected) => {
    expect(formatINR(input)).toBe(expected);
  });

  it("shows a dash for a missing value, never ₹0", () => {
    expect(formatINR(null)).toBe(DASH);
    expect(formatINR(undefined)).toBe(DASH);
  });

  it("signs gains when asked, but never zero", () => {
    expect(formatINR("37200.00", { signed: true })).toBe("+₹37,200.00");
    expect(formatINR("-21060.00", { signed: true })).toBe("-₹21,060.00");
    expect(formatINR("0.00", { signed: true })).toBe("₹0.00");
  });

  it("formats prices to four places", () => {
    expect(formatINR("1670.672", { places: 4 })).toBe("₹1,670.6720");
    expect(formatINR("731.0000", { places: 4 })).toBe("₹731.0000");
  });

  it.each(["abc", "1e5", "1,000", "", " ", "1.2.3", "+5"])("rejects %j", (bad) => {
    expect(() => formatINR(bad)).toThrow();
  });
});

describe("formatQty", () => {
  it.each([
    ["240.0000", "240"],
    ["59.8562", "59.8562"],
    ["1500.5000", "1,500.5"],
    ["0.0000", "0"],
    ["100000", "1,00,000"],
    ["-10.2500", "-10.25"],
    ["-0.0000", "0"],
  ])("%s → %s", (input, expected) => {
    expect(formatQty(input)).toBe(expected);
  });

  it("shows a dash for a missing value", () => {
    expect(formatQty(null)).toBe(DASH);
  });
});

describe("formatPct", () => {
  it.each([
    ["34.25", {}, "34.25%"],
    ["34.25", { signed: true }, "+34.25%"],
    ["-1.86", { signed: true }, "-1.86%"],
    ["0.00", { signed: true }, "0.00%"],
    ["100", {}, "100.00%"],
  ])("%s %j → %s", (input, opts, expected) => {
    expect(formatPct(input, opts)).toBe(expected);
  });

  it("shows a dash for a missing value", () => {
    expect(formatPct(null)).toBe(DASH);
  });
});

describe("compareDecimal and signOf", () => {
  it("orders by value, not by text", () => {
    expect(compareDecimal("9.5", "10")).toBe(-1);
    expect(compareDecimal("10.00", "10")).toBe(0);
    expect(compareDecimal("-2", "-10")).toBe(1);
    expect(compareDecimal("0.0001", "0")).toBe(1);
    expect(["10", "9.5", "-1", "100"].sort(compareDecimal)).toEqual(["-1", "9.5", "10", "100"]);
  });

  it("reports the sign", () => {
    expect(signOf("-0.01")).toBe(-1);
    expect(signOf("0.00")).toBe(0);
    expect(signOf("-0.00")).toBe(0);
    expect(signOf("3")).toBe(1);
    expect(signOf(null)).toBe(0);
  });
});

describe("formatPrice", () => {
  it("keeps a NAV's four decimals", () => expect(formatPrice("812.3456")).toBe("₹812.3456"));
  it("keeps three decimals as three", () => expect(formatPrice("10.125")).toBe("₹10.125"));
  it("pads a whole price to two", () => expect(formatPrice("1500")).toBe("₹1,500.00"));
  it("pads one decimal to two", () => expect(formatPrice("1500.5")).toBe("₹1,500.50"));
  it("rounds beyond four, half up", () => expect(formatPrice("812.34565")).toBe("₹812.3457"));
  it("groups lakhs", () => expect(formatPrice("123456.7891")).toBe("₹1,23,456.7891"));
  it("trims API padding to two", () => expect(formatPrice("737.2500")).toBe("₹737.25"));
  it("trims padding but keeps three", () => expect(formatPrice("10.1250")).toBe("₹10.125"));
  it("trims an all-zero fraction", () => expect(formatPrice("1650.0000")).toBe("₹1,650.00"));
  it("shows a dash for null", () => expect(formatPrice(null)).toBe("—"));
});
