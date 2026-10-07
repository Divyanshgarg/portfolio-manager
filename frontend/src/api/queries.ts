import {
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  api,
  type AccountCreate,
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
  instruments: ["instruments"] as const,
  instrument: (instrumentId: string) => ["instruments", instrumentId] as const,
};

/** Everything derived from the ledger or the price store. */
const LEDGER_DERIVED = ["summary", "holdings", "valuations", "lots", "transactions", "prices"];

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
  return useMutation({ mutationFn: () => api.fetchPrices(), onSuccess: () => invalidateLedger(qc) });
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
