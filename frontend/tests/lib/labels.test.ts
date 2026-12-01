import { describe, expect, it } from "vitest";
import { corporateActionText, priceSourceLabel } from "../../src/lib/labels";

describe("corporateActionText", () => {
  it.each([
    ["BONUS", 1, 1, "1 new per 1 held"],
    ["BONUS", 2, 1, "1 new per 2 held"],
    ["SPLIT", 1, 5, "1 → 5"],
    ["SPLIT", 10, 1, "10 → 1"],
  ] as const)("%s %s:%s", (type, from, to, expected) => {
    expect(corporateActionText(type, from, to)).toBe(expected);
  });

  it("is null for other types or missing ratios", () => {
    expect(corporateActionText("BUY", null, null)).toBeNull();
    expect(corporateActionText("BONUS", null, 1)).toBeNull();
  });
});

describe("priceSourceLabel", () => {
  it.each([
    ["nse-udiff", "NSE"],
    ["nse-legacy", "NSE"],
    ["bse-udiff", "BSE"],
    ["amfi", "AMFI"],
    ["mfapi", "AMFI via mfapi.in"],
    ["nse-index", "NSE indices"],
    ["something-new", "something-new"],
  ])("%s is %s", (source, label) => {
    expect(priceSourceLabel(source)).toBe(label);
  });
});
