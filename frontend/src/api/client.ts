import type { components } from "./schema";

export type Schemas = components["schemas"];
export type Summary = Schemas["PortfolioSummaryOut"];
export type ClassWeight = Schemas["ClassWeightOut"];
export type Holding = Schemas["HoldingOut"];
export type Lot = Schemas["LotOut"];
export type ValuationPoint = Schemas["ValuationPointOut"];
export type Price = Schemas["PriceOut"];
export type Transaction = Schemas["TransactionOut"];
/** The generated request type admits a JSON number for money; the backend 422s on one. */
export type TransactionCreate = Omit<
  Schemas["TransactionCreate"],
  "quantity" | "price" | "fees" | "taxes" | "amount"
> & { quantity: string; price: string; fees?: string; taxes?: string; amount?: string | null };
export type Ticker = Schemas["TickerOut"];
export type AccountSummary = Schemas["AccountSummaryOut"];
export type Account = Schemas["AccountOut"];
export type AccountCreate = Schemas["AccountCreate"];
export type Instrument = Schemas["InstrumentOut"];
export type InstrumentCreate = Schemas["InstrumentCreate"];
export type FetchReport = Schemas["FetchReportOut"];
export type RefreshStatus = Schemas["RefreshStatusOut"];
export type AccountType = Schemas["AccountType"];
export type AssetClass = Schemas["AssetClass"];
export type TxnType = Schemas["TxnType"];
export type ValuationMethod = Schemas["ValuationMethod"];
export type HoldingsUpload = Schemas["HoldingsUpload"];
export type HoldingsPreview = Schemas["HoldingsPreviewOut"];
export type PlannedHolding = Schemas["PlannedHoldingOut"];
export type NewInstrument = Schemas["NewInstrumentOut"];
export type ImportBatch = Schemas["ImportBatchOut"];

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

interface ValidationItem {
  loc?: unknown;
  msg?: unknown;
}

/** FastAPI's `detail`: a string, or a 422's list of {loc, msg}, as readable lines. */
export function detailOf(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const lines = detail.map((item: unknown) => {
        if (typeof item !== "object" || item === null) return String(item);
        const { loc: rawLoc, msg: rawMsg } = item as ValidationItem;
        const loc = Array.isArray(rawLoc) ? rawLoc.filter((part) => part !== "body").join(".") : "";
        const msg = String(rawMsg ?? "invalid");
        return loc ? `${loc}: ${msg}` : msg;
      });
      if (lines.length > 0) return lines.join("\n");
    }
  }
  return `HTTP ${status}`;
}

type Query = Record<string, string | null | undefined>;

function url(path: string, query?: Query): string {
  const u = new URL(`/api${path}`, window.location.origin);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value != null && value !== "") u.searchParams.set(key, value);
  }
  return u.toString();
}

async function request<T>(
  method: "GET" | "POST",
  path: string,
  { query, body }: { query?: Query; body?: unknown } = {},
): Promise<T> {
  const response = await fetch(url(path, query), {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }
  if (!response.ok) throw new ApiError(response.status, detailOf(parsed, response.status));
  return parsed as T;
}

export interface TransactionFilters {
  account_id?: string;
  instrument_id?: string;
  txn_type?: string;
  from?: string;
  to?: string;
}

export interface LotFilter {
  instrument_id?: string;
  account_id?: string;
}

const id = encodeURIComponent;

export const api = {
  summary: (asOf?: string) =>
    request<Summary>("GET", "/portfolio/summary", { query: { as_of: asOf } }),
  ticker: () => request<Ticker[]>("GET", "/market/ticker"),
  accountSummaries: (asOf?: string) =>
    request<AccountSummary[]>("GET", "/portfolio/accounts", { query: { as_of: asOf } }),
  holdings: (asOf?: string) => request<Holding[]>("GET", "/holdings", { query: { as_of: asOf } }),
  valuations: (from: string, to?: string) =>
    request<ValuationPoint[]>("GET", "/valuations", { query: { from, to } }),
  prices: (instrumentId: string, from: string, to?: string) =>
    request<Price[]>("GET", `/prices/${id(instrumentId)}`, { query: { from, to } }),
  lots: (filter: LotFilter) => request<Lot[]>("GET", "/lots", { query: { ...filter } }),
  transactions: (filters: TransactionFilters) =>
    request<Transaction[]>("GET", "/transactions", { query: { ...filters } }),
  createTransaction: (body: TransactionCreate) =>
    request<Transaction>("POST", "/transactions", { body }),
  reverseTransaction: (txnId: string, reason: string) =>
    request<Transaction>("POST", `/transactions/${id(txnId)}/reverse`, { body: { reason } }),
  accounts: () => request<Account[]>("GET", "/accounts"),
  createAccount: (body: AccountCreate) => request<Account>("POST", "/accounts", { body }),
  instruments: () => request<Instrument[]>("GET", "/instruments"),
  instrument: (instrumentId: string) =>
    request<Instrument>("GET", `/instruments/${id(instrumentId)}`),
  createInstrument: (body: InstrumentCreate) =>
    request<Instrument>("POST", "/instruments", { body }),
  fetchPrices: () => request<FetchReport>("POST", "/prices/fetch"),
  refreshStatus: () => request<RefreshStatus>("GET", "/prices/refresh-status"),
  previewHoldings: (body: HoldingsUpload) =>
    request<HoldingsPreview>("POST", "/imports/zerodha-holdings/preview", { body }),
  commitHoldings: (body: HoldingsUpload) =>
    request<ImportBatch>("POST", "/imports/zerodha-holdings/commit", { body }),
  imports: () => request<ImportBatch[]>("GET", "/imports"),
  undoImport: (batchId: string) => request<ImportBatch>("POST", `/imports/${id(batchId)}/undo`),
};
