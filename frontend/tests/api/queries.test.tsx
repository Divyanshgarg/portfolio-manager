import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { useCreateTransaction, useFetchPrices, useReverseTransaction, useSummary } from "../../src/api/queries";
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
});
