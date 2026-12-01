import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { useCommitHoldings, useCreateTransaction, useFetchPrices, useReverseTransaction, useSummary } from "../../src/api/queries";
import { http, HttpResponse } from "msw";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { testQueryClient } from "../render";

function wrapperFor(qc = testQueryClient()) {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return { qc, wrapper };
}

describe("queries", () => {
  it("loads the summary", async () => {
    const { wrapper } = wrapperFor();
    const { result } = renderHook(() => useSummary(), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.unrealized_gain_pct).toBe("34.25");
  });

  it.each([
    ["a booking", () => useCreateTransaction(), {
      account_id: "ZERODHA", instrument_id: "INFY", txn_type: "BUY",
      trade_date: "2026-10-01", quantity: "1", price: "1000", fees: "0", taxes: "0",
    }],
    ["a reversal", () => useReverseTransaction(), { id: "t-buy", reason: "x" }],
    ["a price fetch", () => useFetchPrices(), undefined],
  ] as const)("invalidates everything derived from the ledger after %s", async (_name, hook, vars) => {
    const { qc, wrapper } = wrapperFor();
    const spy = vi.spyOn(qc, "invalidateQueries");
    const { result } = renderHook(hook as () => { mutateAsync: (v: unknown) => Promise<unknown> }, { wrapper });

    await result.current.mutateAsync(vars);

    const invalidated = spy.mock.calls.map(([arg]) => arg?.queryKey?.[0]);
    expect(invalidated).toEqual(expect.arrayContaining(
      ["summary", "holdings", "valuations", "lots", "transactions", "prices"]));
  });

  it("refreshes the price-refresh status after a holdings import so the backfill is noticed", async () => {
    server.use(http.post(`${API}/imports/zerodha-holdings/commit`, () => HttpResponse.json({ id: "b1" })));
    const { qc, wrapper } = wrapperFor();
    const spy = vi.spyOn(qc, "invalidateQueries");
    const { result } = renderHook(() => useCommitHoldings(), { wrapper });

    await result.current.mutateAsync({ account_id: "ZERODHA", file_name: "h.xlsx", content_base64: "AAAA" });

    expect(spy.mock.calls.map(([arg]) => arg?.queryKey?.[0])).toContain("refreshStatus");
  });
});
