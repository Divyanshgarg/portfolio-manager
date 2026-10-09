import type { TransactionCreate } from "../../api/client";

export const FORM_TYPES = ["BUY", "SELL", "DIVIDEND", "INTEREST", "BONUS", "SPLIT"] as const;
export type FormType = (typeof FORM_TYPES)[number];
export type FieldName = "quantity" | "price" | "fees" | "taxes" | "amount" | "ratio_from" | "ratio_to";

export interface FormValues {
  txn_type: FormType;
  account_id: string;
  instrument_id: string;
  trade_date: string;
  quantity: string;
  price: string;
  fees: string;
  taxes: string;
  amount: string;
  ratio_from: string;
  ratio_to: string;
  notes: string;
}

export const EMPTY_FORM: FormValues = {
  txn_type: "BUY", account_id: "", instrument_id: "", trade_date: "", quantity: "", price: "",
  fees: "", taxes: "", amount: "", ratio_from: "", ratio_to: "", notes: "",
};

export const FIELD_LABELS: Record<FieldName, string> = {
  quantity: "Quantity", price: "Price", fees: "Fees", taxes: "Taxes", amount: "Amount",
  ratio_from: "Ratio from", ratio_to: "Ratio to",
};

export function fieldsFor(type: FormType): FieldName[] {
  switch (type) {
    case "BUY":
    case "SELL":
      return ["quantity", "price", "fees", "taxes"];
    case "DIVIDEND":
    case "INTEREST":
      return ["amount", "taxes"];
    case "BONUS":
    case "SPLIT":
      return ["ratio_from", "ratio_to"];
  }
}

const DECIMAL = /^\d+(\.\d+)?$/;
const WHOLE = /^[1-9]\d*$/;
const REQUIRED: Record<FormType, FieldName[]> = {
  BUY: ["quantity", "price"], SELL: ["quantity", "price"],
  DIVIDEND: ["amount"], INTEREST: ["amount"],
  BONUS: ["ratio_from", "ratio_to"], SPLIT: ["ratio_from", "ratio_to"],
};

const isZero = (v: string) => /^0+(\.0+)?$/.test(v);

export function validate(v: FormValues): Partial<Record<keyof FormValues, string>> {
  const errors: Partial<Record<keyof FormValues, string>> = {};
  for (const key of ["account_id", "instrument_id", "trade_date"] as const) {
    if (!v[key]) errors[key] = "Required";
  }
  const required = REQUIRED[v.txn_type];
  for (const field of fieldsFor(v.txn_type)) {
    const value = v[field].trim();
    if (!value) {
      if (required.includes(field)) errors[field] = "Required";
      continue;
    }
    if (field === "ratio_from" || field === "ratio_to") {
      if (!WHOLE.test(value)) errors[field] = "Enter a whole number above zero";
    } else if (!DECIMAL.test(value)) {
      errors[field] = "Enter a number like 1500.50";
    } else if (required.includes(field) && isZero(value)) {
      errors[field] = "Must be more than zero";
    }
  }
  return errors;
}

export function buildPayload(v: FormValues): TransactionCreate {
  const base = {
    account_id: v.account_id,
    instrument_id: v.instrument_id,
    txn_type: v.txn_type,
    trade_date: v.trade_date,
    notes: v.notes.trim() || null,
  };
  const orZero = (s: string) => s.trim() || "0";
  switch (v.txn_type) {
    case "BUY":
    case "SELL":
      return { ...base, quantity: v.quantity.trim(), price: v.price.trim(), fees: orZero(v.fees), taxes: orZero(v.taxes) };
    case "DIVIDEND":
    case "INTEREST":
      return { ...base, quantity: "0", price: "0", amount: v.amount.trim(), taxes: orZero(v.taxes) };
    case "BONUS":
    case "SPLIT":
      return { ...base, quantity: "0", price: "0",
               ratio_from: parseInt(v.ratio_from, 10), ratio_to: parseInt(v.ratio_to, 10) };
  }
}
