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

export const assetClassLabel = (code: string): string => ASSET_CLASSES[code] ?? code;
export const txnTypeLabel = (code: string): string => TXN_TYPES[code] ?? code;
