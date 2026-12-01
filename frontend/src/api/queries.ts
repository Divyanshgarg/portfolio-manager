import {
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import {
  api,
  type AccountCreate,
  type HoldingsUpload,
  type InstrumentCreate,
  type LotFilter,
  type TransactionCreate,
  type TransactionFilters,
} from "./client";

export const keys = {
  summary: ["summary"] as const,
  holdings: ["holdings"] as const,
  valuations: (from: string, to?: string) => ["valuations", from, to ?? null] as const,
  prices: (instrumentId: string, from: string) => ["prices", instrumentId, from] as const,
  lots: (filter: LotFilter) => ["lots", filter] as const,
  transactions: (filters: TransactionFilters) => ["transactions", filters] as const,
  accounts: ["accounts"] as const,
  ticker: ["ticker"] as const,
  accountSummaries: ["account-summaries"] as const,
  instruments: ["instruments"] as const,
  instrument: (instrumentId: string) => ["instruments", instrumentId] as const,
  imports: ["imports"] as const,
  // Not under "prices": invalidateLedger must not refetch it.
  refreshStatus: ["refreshStatus"] as const,
};

/** How often the dashboard asks whether a running price refresh has finished. */
export const REFRESH_POLL_MS = 2000;

/** Everything derived from the ledger or the price store. */
const LEDGER_DERIVED = [
  "summary",
  "holdings",
  "valuations",
  "lots",
  "transactions",
  "prices",
  "ticker",
  "account-summaries",
];

export function invalidateLedger(qc: QueryClient): Promise<void[]> {
  return Promise.all(LEDGER_DERIVED.map((key) => qc.invalidateQueries({ queryKey: [key] })));
}

export const useSummary = () => useQuery({ queryKey: keys.summary, queryFn: () => api.summary() });
export const useHoldings = () => useQuery({ queryKey: keys.holdings, queryFn: () => api.holdings() });
export const useValuations = (from: string, to?: string) =>
  useQuery({ queryKey: keys.valuations(from, to), queryFn: () => api.valuations(from, to) });
export const usePrices = (instrumentId: string, from: string) =>
  useQuery({ queryKey: keys.prices(instrumentId, from), queryFn: () => api.prices(instrumentId, from) });
export const useLots = (filter: LotFilter, enabled = true) =>
  useQuery({ queryKey: keys.lots(filter), queryFn: () => api.lots(filter), enabled });
export const useTransactions = (filters: TransactionFilters) =>
  useQuery({ queryKey: keys.transactions(filters), queryFn: () => api.transactions(filters) });
export const useTicker = () => useQuery({ queryKey: keys.ticker, queryFn: api.ticker });
export const useAccountSummaries = () =>
  useQuery({ queryKey: keys.accountSummaries, queryFn: () => api.accountSummaries() });
export const useAccounts = () => useQuery({ queryKey: keys.accounts, queryFn: api.accounts });
export const useInstruments = () => useQuery({ queryKey: keys.instruments, queryFn: api.instruments });
export const useInstrument = (instrumentId: string) =>
  useQuery({ queryKey: keys.instrument(instrumentId), queryFn: () => api.instrument(instrumentId) });

export function useCreateTransaction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TransactionCreate) => api.createTransaction(body),
    onSuccess: () => invalidateLedger(qc),
  });
}

export function useReverseTransaction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) =>
      api.reverseTransaction(id, reason),
    onSuccess: () => invalidateLedger(qc),
  });
}

export function useFetchPrices() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.fetchPrices(),
    onSuccess: () => invalidateLedger(qc),
    // The server's last_report is now this press's, success or failure; without
    // this a cached status would bring back an older report after a remount.
    onSettled: () => qc.invalidateQueries({ queryKey: keys.refreshStatus }),
  });
}

/**
 * Whether a price refresh is running on the server (the desktop app's launch
 * fetch, or a button press), and the last one's report. Asked once on mount,
 * then every REFRESH_POLL_MS while one is running; when it ends, everything
 * the new prices feed is reloaded.
 */
export function useRefreshStatus() {
  const qc = useQueryClient();
  const status = useQuery({
    queryKey: keys.refreshStatus,
    queryFn: api.refreshStatus,
    refetchInterval: (query) => (query.state.data?.running ? REFRESH_POLL_MS : false),
  });
  const running = status.data?.running ?? false;
  const wasRunning = useRef(running);
  useEffect(() => {
    if (wasRunning.current && !running) void invalidateLedger(qc);
    wasRunning.current = running;
  }, [running, qc]);
  return status;
}

export function useCreateAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: AccountCreate) => api.createAccount(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.accounts }),
  });
}

export function useCreateInstrument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: InstrumentCreate) => api.createInstrument(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.instruments }),
  });
}

export const useImports = () => useQuery({ queryKey: keys.imports, queryFn: api.imports });

export function usePreviewHoldings() {
  return useMutation({ mutationFn: (body: HoldingsUpload) => api.previewHoldings(body) });
}

/** A commit books transactions and may create instruments, so both are reloaded. */
export function useCommitHoldings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: HoldingsUpload) => api.commitHoldings(body),
    onSuccess: () => Promise.all([
      invalidateLedger(qc),
      qc.invalidateQueries({ queryKey: keys.imports }),
      qc.invalidateQueries({ queryKey: keys.instruments }),
      qc.invalidateQueries({ queryKey: keys.refreshStatus }),
    ]),
  });
}

export function useUndoImport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (batchId: string) => api.undoImport(batchId),
    onSuccess: () => Promise.all([invalidateLedger(qc), qc.invalidateQueries({ queryKey: keys.imports })]),
  });
}
