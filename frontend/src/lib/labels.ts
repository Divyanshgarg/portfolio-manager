const ASSET_CLASSES: Record<string, string> = {
  EQUITY: "Equity", DEBT: "Debt", HYBRID: "Hybrid", GOLD: "Gold",
  REAL_ESTATE: "Real estate", CASH: "Cash", ALTERNATIVE: "Alternative",
};

const TXN_TYPES: Record<string, string> = {
  BUY: "Buy", SELL: "Sell", DIVIDEND: "Dividend", INTEREST: "Interest",
  CONTRIBUTION: "Contribution", WITHDRAWAL: "Withdrawal", FEE: "Fee", TAX: "Tax",
  SPLIT: "Split", BONUS: "Bonus", MERGER_IN: "Merger in", MERGER_OUT: "Merger out",
  TRANSFER_IN: "Transfer in", TRANSFER_OUT: "Transfer out", REVALUATION: "Revaluation",
};

// A stored price's `source`, named for a person. Both NSE formats are NSE.
const PRICE_SOURCES: Record<string, string> = {
  "nse-udiff": "NSE", "nse-legacy": "NSE", "bse-udiff": "BSE",
  amfi: "AMFI", mfapi: "AMFI via mfapi.in", "nse-index": "NSE indices",
};

export const assetClassLabel = (code: string): string => ASSET_CLASSES[code] ?? code;
export const priceSourceLabel = (source: string): string => PRICE_SOURCES[source] ?? source;
export const txnTypeLabel = (code: string): string => TXN_TYPES[code] ?? code;

export function corporateActionText(
  txnType: string, ratioFrom: number | null | undefined, ratioTo: number | null | undefined,
): string | null {
  if (ratioFrom == null || ratioTo == null) return null;
  if (txnType === "BONUS") return `${ratioTo} new per ${ratioFrom} held`;
  if (txnType === "SPLIT") return `${ratioFrom} → ${ratioTo}`;
  return null;
}
