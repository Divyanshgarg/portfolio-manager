import { describe, expect, it } from "vitest";
import { buildPayload, EMPTY_FORM, fieldsFor, validate } from "../../src/pages/transactions/form";

const base = { ...EMPTY_FORM, account_id: "ZERODHA", instrument_id: "INFY", trade_date: "2026-10-01" };

describe("fieldsFor", () => {
  it.each([
    ["BUY", ["quantity", "price", "fees", "taxes"]],
    ["SELL", ["quantity", "price", "fees", "taxes"]],
    ["DIVIDEND", ["amount", "taxes"]],
    ["INTEREST", ["amount", "taxes"]],
    ["BONUS", ["ratio_from", "ratio_to"]],
    ["SPLIT", ["ratio_from", "ratio_to"]],
  ] as const)("%s", (type, fields) => {
    expect(fieldsFor(type)).toEqual(fields);
  });
});

describe("buildPayload", () => {
  it("sends a trade's money as strings with zero defaults", () => {
    expect(buildPayload({ ...base, quantity: "10", price: "1500.50", notes: "  " })).toEqual({
      account_id: "ZERODHA", instrument_id: "INFY", txn_type: "BUY", trade_date: "2026-10-01",
      notes: null, quantity: "10", price: "1500.50", fees: "0", taxes: "0",
    });
  });

  it("sends a dividend as an amount with zero quantity and price", () => {
    expect(buildPayload({ ...base, txn_type: "DIVIDEND", amount: "5000", taxes: "500", notes: "FY26 final" }))
      .toEqual({
        account_id: "ZERODHA", instrument_id: "INFY", txn_type: "DIVIDEND", trade_date: "2026-10-01",
        notes: "FY26 final", quantity: "0", price: "0", amount: "5000", taxes: "500",
      });
  });

  it("sends a bonus ratio as integers", () => {
    expect(buildPayload({ ...base, txn_type: "BONUS", ratio_from: "1", ratio_to: "1" })).toEqual({
      account_id: "ZERODHA", instrument_id: "INFY", txn_type: "BONUS", trade_date: "2026-10-01",
      notes: null, quantity: "0", price: "0", ratio_from: 1, ratio_to: 1,
    });
  });
});

describe("buildPayload ratios", () => {
  it("keeps the ratio direction: from stays from, to stays to", () => {
    expect(buildPayload({ ...base, txn_type: "SPLIT", ratio_from: "1", ratio_to: "5" })).toMatchObject({
      txn_type: "SPLIT", ratio_from: 1, ratio_to: 5,
    });
  });
});

describe("validate", () => {
  it("requires an amount for a dividend", () => {
    expect(validate({ ...base, txn_type: "DIVIDEND", amount: "" })).toEqual({ amount: "Required" });
  });

  it("rejects a zero quantity written with decimals", () => {
    expect(validate({ ...base, quantity: "0.00", price: "10" })).toEqual({ quantity: "Must be more than zero" });
  });

  it("requires the common fields", () => {
    expect(validate({ ...EMPTY_FORM, quantity: "1", price: "1" })).toEqual({
      account_id: "Required", instrument_id: "Required", trade_date: "Required",
    });
  });

  it("requires a positive quantity and price for a trade", () => {
    expect(validate({ ...base, quantity: "0", price: "" })).toEqual({
      quantity: "Must be more than zero", price: "Required",
    });
  });

  it("rejects text, commas and negatives in money", () => {
    expect(validate({ ...base, quantity: "1,000", price: "-5", fees: "abc" })).toEqual({
      quantity: "Enter a number like 1500.50", price: "Enter a number like 1500.50",
      fees: "Enter a number like 1500.50",
    });
  });

  it("checks only the fields of the chosen type", () => {
    expect(validate({ ...base, txn_type: "DIVIDEND", amount: "5000", quantity: "junk" })).toEqual({});
  });

  it("requires whole-number ratios", () => {
    expect(validate({ ...base, txn_type: "SPLIT", ratio_from: "0", ratio_to: "1.5" })).toEqual({
      ratio_from: "Enter a whole number above zero", ratio_to: "Enter a whole number above zero",
    });
  });
});
