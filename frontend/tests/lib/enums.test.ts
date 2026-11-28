import { describe, expect, it } from "vitest";
import spec from "../../src/api/openapi.json";
import { ACCOUNT_TYPES, ASSET_CLASSES, TXN_TYPES, VALUATION_METHODS } from "../../src/lib/enums";

const enumOf = (name: "AccountType" | "AssetClass" | "TxnType" | "ValuationMethod") =>
  [...(spec.components.schemas[name] as { enum: string[] }).enum].sort();

describe("enum lists match the API", () => {
  it.each([
    ["AccountType", ACCOUNT_TYPES],
    ["AssetClass", ASSET_CLASSES],
    ["TxnType", TXN_TYPES],
    ["ValuationMethod", VALUATION_METHODS],
  ] as const)("%s", (name, list) => {
    expect([...list].sort()).toEqual(enumOf(name));
  });
});
