import type {
  Account, AccountSummary, FetchReport, Holding, Instrument, Lot, Price, RefreshStatus, Summary, Transaction,
  Ticker, ValuationPoint,
} from "../../src/api/client";

export const summary: Summary = {
  as_of: "2026-10-07",
  market_value: "617791.59",
  cost_basis: "460172.58",
  unrealized_gain: "157619.01",
  unrealized_gain_pct: "34.25",
  latest_price_date: "2026-10-06",
  positions: 3,
  unpriced: 0,
  stale: 0,
  adjusted: 0,
  day_change: null,
  day_change_pct: null,
  by_asset_class: [
    { asset_class: "EQUITY", market_value: "483090.00", weight_pct: "78.20" },
    { asset_class: "HYBRID", market_value: "134701.59", weight_pct: "21.80" },
  ],
};

const base = { account_id: "ZERODHA", account_name: "Zerodha", stale: false, price_adjusted: false,
               price_date: "2026-10-06",
               prev_close: null, day_change: null, day_change_pct: null, avg_cost: null };

export const holdings: Holding[] = [
  { ...base, instrument_id: "INFY", instrument_name: "Infosys", asset_class: "EQUITY",
    quantity: "300.0000", cost_basis: "162172.50", price: "1020.5000", market_value: "306150.00",
    unrealized_gain: "143977.50", unrealized_gain_pct: "88.78", weight_pct: "49.56" },
  { ...base, instrument_id: "HDFCBANK", instrument_name: "HDFC Bank", asset_class: "EQUITY",
    quantity: "240.0000", cost_basis: "198000.00", price: "737.2500", market_value: "176940.00",
    unrealized_gain: "-21060.00", unrealized_gain_pct: "-10.64", weight_pct: "28.64" },
  { ...base, account_id: "KUVERA", account_name: "Kuvera", instrument_id: "HDFCFLEXI",
    instrument_name: "HDFC Flexi Cap Fund - Direct Growth", asset_class: "HYBRID",
    quantity: "59.8562", cost_basis: "100000.08", price: "2250.4200", market_value: "134701.59",
    unrealized_gain: "34701.51", unrealized_gain_pct: "34.70", weight_pct: "21.80" },
];

export const valuations: ValuationPoint[] = [
  { valuation_date: "2026-10-05", market_value: "612000.00", cost_basis: "460172.58",
    unrealized_gain: "151827.42", positions: 3, unpriced: 0, stale: 0, adjusted: 0 },
  { valuation_date: "2026-10-06", market_value: "617791.59", cost_basis: "460172.58",
    unrealized_gain: "157619.01", positions: 3, unpriced: 0, stale: 0, adjusted: 0 },
];

export const lots: Lot[] = [
  { lot_id: "lot-buy", account_id: "ZERODHA", instrument_id: "HDFCBANK", acquired_on: "2023-08-08",
    remaining_quantity: "120.0000", remaining_cost: "198000.00", cost_per_unit: "1650.0000",
    is_bonus: false },
  { lot_id: "lot-bonus", account_id: "ZERODHA", instrument_id: "HDFCBANK", acquired_on: "2025-08-26",
    remaining_quantity: "120.0000", remaining_cost: "0.00", cost_per_unit: "0.0000", is_bonus: true },
];

const txn = {
  account_id: "ZERODHA", fees: "0.00", taxes: "0.00", notes: null, reverses_txn_id: null,
  ratio_from: null, ratio_to: null, reversed_by: null,
};

export const transactions: Transaction[] = [
  { ...txn, id: "t-bonus", instrument_id: "HDFCBANK", txn_type: "BONUS", trade_date: "2025-08-26",
    quantity: "0.0000", price: "0.0000", gross_amount: "0.00", net_amount: "0.00",
    ratio_from: 1, ratio_to: 1 },
  { ...txn, id: "t-sell", instrument_id: "HDFCBANK", txn_type: "SELL", trade_date: "2025-08-01",
    quantity: "300.0000", price: "2012.2000", gross_amount: "603660.00", fees: "30.00",
    net_amount: "603630.00" },
  { ...txn, id: "t-buy", instrument_id: "HDFCBANK", txn_type: "BUY", trade_date: "2023-08-08",
    quantity: "180.0000", price: "1649.9000", gross_amount: "296982.00", fees: "18.00",
    net_amount: "297000.00" },
];

export const accounts: Account[] = [
  { id: "ZERODHA", name: "Zerodha", institution: "Zerodha", account_type: "DEMAT",
    currency: "INR", is_active: true },
  { id: "KUVERA", name: "Kuvera", institution: "Kuvera", account_type: "DEMAT",
    currency: "INR", is_active: true },
];

export const instruments: Instrument[] = [
  { id: "HDFCBANK", isin: "INE040A01034", symbol: "HDFCBANK", exchange: "NSE",
    amfi_scheme_code: null, name: "HDFC Bank", asset_class: "EQUITY",
    valuation_method: "MARKET_PRICE" },
  { id: "INFY", isin: "INE009A01021", symbol: "INFY", exchange: "NSE", amfi_scheme_code: null,
    name: "Infosys", asset_class: "EQUITY", valuation_method: "MARKET_PRICE" },
  { id: "HDFCFLEXI", isin: null, symbol: null, exchange: null, amfi_scheme_code: "118955",
    name: "HDFC Flexi Cap Fund - Direct Growth", asset_class: "HYBRID",
    valuation_method: "MARKET_PRICE" },
];

export const prices: Price[] = [
  { price_date: "2026-10-05", close: "730.1000", source: "nse-udiff" },
  { price_date: "2026-10-06", close: "737.2500", source: "nse-udiff" },
];

export const fetchReport: FetchReport = {
  prices_written: 12, days_ok: 5, days_no_trading: 2, days_failed: 0, days_pending: 0,
  days_skipped: 0, failures: [], warnings: [], unroutable: [], unmatched: [],
  earliest_price_date: "2026-10-01",
};

/** No refresh running and none finished since the server started: `make dev`'s steady state. */
export const refreshIdle: RefreshStatus = { running: false, last_report: null };

export const ticker: Ticker[] = [
  { instrument_id: "NIFTY50", name: "NIFTY 50", close: "24120.5000", prev_close: "24000.5000",
    price_date: "2026-10-06", change: "120.0000", change_pct: "0.50" },
];

export const accountSummaries: AccountSummary[] = [
  { account_id: "ZERODHA", name: "Zerodha", institution: "Zerodha", account_type: "DEMAT",
    is_active: true, holdings: 2, unpriced: 0, market_value: "483090.00", cost_basis: "350000.00",
    unrealized_gain: "133090.00", unrealized_gain_pct: "38.03", day_change: null,
    day_change_pct: null },
  { account_id: "KUVERA", name: "Kuvera", institution: "Kuvera", account_type: "DEMAT",
    is_active: true, holdings: 1, unpriced: 0, market_value: "134701.59", cost_basis: "110172.58",
    unrealized_gain: "24529.01", unrealized_gain_pct: "22.26", day_change: null,
    day_change_pct: null },
];
