import type { AccountType, AssetClass, TxnType, ValuationMethod } from "../api/client";

// Kept equal to the API's enums by tests/lib/enums.test.ts.
export const ACCOUNT_TYPES: readonly AccountType[] =
  ["DEMAT", "SAVINGS", "FD", "PPF", "EPF", "NPS", "PROPERTY", "PHYSICAL", "RSU", "OTHER"];
export const ASSET_CLASSES: readonly AssetClass[] =
  ["EQUITY", "DEBT", "HYBRID", "GOLD", "REAL_ESTATE", "CASH", "ALTERNATIVE"];
export const VALUATION_METHODS: readonly ValuationMethod[] =
  ["MARKET_PRICE", "ACCRUAL", "NAV_STATEMENT", "MANUAL_MARK"];
export const EXCHANGES = ["", "NSE", "INDEX"] as const;
export const TXN_TYPES: readonly TxnType[] = [
  "BUY", "SELL", "DIVIDEND", "INTEREST", "CONTRIBUTION", "WITHDRAWAL", "FEE", "TAX",
  "SPLIT", "BONUS", "MERGER_IN", "MERGER_OUT", "TRANSFER_IN", "TRANSFER_OUT", "REVALUATION",
];
