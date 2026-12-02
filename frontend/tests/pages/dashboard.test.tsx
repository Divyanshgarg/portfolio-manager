import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { QueryClient } from "@tanstack/react-query";
import { renderRoute } from "../render";

function captureValuationRequests() {
  const seen: string[] = [];
  server.use(http.get(`${API}/valuations`, ({ request }) => {
    seen.push(new URL(request.url).search);
    return HttpResponse.json(f.valuations);
  }));
  return seen;
}

describe("Dashboard", () => {
  it("shows net worth, invested and gain formatted from the server's strings", async () => {
    renderRoute("/");

    expect(await screen.findByTestId("net-worth")).toHaveTextContent("₹6,17,791.59");
    expect(screen.getByTestId("invested")).toHaveTextContent("₹4,60,172.58");
    expect(screen.getByTestId("unrealized-gain")).toHaveTextContent("+₹1,57,619.01");
    expect(screen.getByTestId("unrealized-gain")).toHaveTextContent("+34.25%");
  });

  it("dashboard shows Day's change from the summary", async () => {
    server.use(http.get(`${API}/portfolio/summary`, () =>
      HttpResponse.json({ ...f.summary, day_change: "-1234.50", day_change_pct: "-0.20" })));
    renderRoute("/");

    const day = await screen.findByTestId("day-change");
    expect(day).toHaveTextContent("-₹1,234.50");
    expect(day).toHaveTextContent("-0.20%");
    expect(within(day).getByText(/1,234\.50/)).toHaveClass("text-loss");
    expect(screen.getByText("Day's change")).toHaveAttribute("title", "Since each holding's previous close");
    expect(screen.getByText("Current value")).toBeInTheDocument();
    expect(screen.getByText("Total P&L")).toBeInTheDocument();
  });

  it("shows a dash when day change is null", async () => {
    renderRoute("/");

    expect(await screen.findByTestId("day-change")).toHaveTextContent("—");
  });

  it("dashboard lists accounts with holdings and links them", async () => {
    server.use(http.get(`${API}/portfolio/accounts`, () => HttpResponse.json([
      ...f.accountSummaries,
      { ...f.accountSummaries[0], account_id: "EMPTY", name: "Empty Acct", holdings: 0, market_value: "0.00" },
    ])));
    renderRoute("/");

    const list = await screen.findByRole("list", { name: "Accounts" });
    expect(within(list).getByRole("link", { name: /Zerodha/ })).toHaveAttribute("href", "/accounts/ZERODHA");
    expect(within(list).getByRole("link", { name: /Kuvera/ })).toHaveAttribute("href", "/accounts/KUVERA");
    expect(within(list).getByText("₹4,83,090.00")).toBeInTheDocument();
    expect(within(list).queryByText(/Empty Acct/)).not.toBeInTheDocument();
  });

  it("shows price freshness and its warnings", async () => {
    server.use(http.get(`${API}/portfolio/summary`, () =>
      HttpResponse.json({ ...f.summary, stale: 1, adjusted: 1 })));
    renderRoute("/");

    expect(await screen.findByText("Prices as of 06 Oct 2026")).toBeInTheDocument();
    expect(screen.getByText("1 stale")).toBeInTheDocument();
    expect(screen.getByText("1 adjusted")).toBeInTheDocument();
  });

  it("refreshes prices and reports the outcome", async () => {
    renderRoute("/");

    await userEvent.click(await screen.findByRole("button", { name: "Refresh prices" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Stored 12 prices");
  });

  it("shows a refresh's problems as a warning", async () => {
    server.use(http.post(`${API}/prices/fetch`, () =>
      HttpResponse.json({ ...f.fetchReport, failures: ["nse 2026-10-06: HTTP 503"] })));
    renderRoute("/");

    await userEvent.click(await screen.findByRole("button", { name: "Refresh prices" }));

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("nse 2026-10-06: HTTP 503");
    expect(status).toHaveTextContent("Warning:");
  });

  it("does not prefix a clean refresh with a warning", async () => {
    renderRoute("/");

    await userEvent.click(await screen.findByRole("button", { name: "Refresh prices" }));

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("Stored 12 prices");
    expect(status).not.toHaveTextContent("Warning:");
  });

  it("shows the API's error and re-enables the button when a refresh fails", async () => {
    server.use(http.post(`${API}/prices/fetch`, () =>
      HttpResponse.json({ detail: "boom" }, { status: 500 })));
    renderRoute("/");

    await userEvent.click(await screen.findByRole("button", { name: "Refresh prices" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
    expect(screen.getByRole("button", { name: "Refresh prices" })).toBeEnabled();
  });

  it("disables the button and says so while a refresh is running", async () => {
    server.use(http.post(`${API}/prices/fetch`, async () => {
      await delay(50);
      return HttpResponse.json(f.fetchReport);
    }));
    renderRoute("/");

    await userEvent.click(await screen.findByRole("button", { name: "Refresh prices" }));

    expect(screen.getByRole("button", { name: "Refreshing…" })).toBeDisabled();
    expect(await screen.findByRole("status")).toHaveTextContent("Stored 12 prices");
    expect(screen.getByRole("button", { name: "Refresh prices" })).toBeEnabled();
  });

  it("shows nothing new when no refresh has run (as under make dev)", async () => {
    renderRoute("/");

    expect(await screen.findByRole("button", { name: "Refresh prices" })).toBeEnabled();
    await screen.findByText("Prices as of 06 Oct 2026");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("shows the launch refresh running, then its report, and reloads the figures", async () => {
    const answers = [
      { running: true, last_report: null },
      { running: false, last_report: { ...f.fetchReport, prices_written: 7 } },
    ];
    let statusCalls = 0;
    let summaryCalls = 0;
    server.use(
      http.get(`${API}/prices/refresh-status`, () =>
        HttpResponse.json(answers[Math.min(statusCalls++, answers.length - 1)])),
      http.get(`${API}/portfolio/summary`, () => {
        summaryCalls++;
        return HttpResponse.json(f.summary);
      }),
    );
    renderRoute("/");

    const button = await screen.findByRole("button", { name: "Refreshing…" });
    expect(button).toBeDisabled();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();

    // The next poll, 2 s later, finds it done.
    expect(await screen.findByRole("status", {}, { timeout: 4000 }))
      .toHaveTextContent("Stored 7 prices");
    expect(screen.getByRole("button", { name: "Refresh prices" })).toBeEnabled();
    await waitFor(() => expect(summaryCalls).toBeGreaterThanOrEqual(2));
    expect(statusCalls).toBe(2); // polling stopped once idle
  }, 10000);

  it("shows a finished launch refresh's report on load", async () => {
    server.use(http.get(`${API}/prices/refresh-status`, () =>
      HttpResponse.json({ running: false,
                          last_report: { ...f.fetchReport, failures: ["amfi: offline"] } })));
    renderRoute("/");

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("Warning:");
    expect(status).toHaveTextContent("amfi: offline");
    expect(screen.getByRole("button", { name: "Refresh prices" })).toBeEnabled();
  });

  it("shows the button's own result over an earlier launch report", async () => {
    server.use(http.get(`${API}/prices/refresh-status`, () =>
      HttpResponse.json({ running: false,
                          last_report: { ...f.fetchReport, prices_written: 3 } })));
    renderRoute("/");
    expect(await screen.findByRole("status")).toHaveTextContent("Stored 3 prices");

    await userEvent.click(screen.getByRole("button", { name: "Refresh prices" }));

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Stored 12 prices"));
  });

  it("shows the button's newer result, not the launch report, after leaving and returning", async () => {
    let status = { running: false, last_report: { ...f.fetchReport, failures: ["amfi: offline"] } };
    server.use(
      http.get(`${API}/prices/refresh-status`, () => HttpResponse.json(status)),
      http.post(`${API}/prices/fetch`, () => {
        status = { running: false, last_report: { ...f.fetchReport, prices_written: 9 } };
        return HttpResponse.json(status.last_report);
      }),
    );
    // As in main.tsx: a 30 s staleTime and the default gcTime, so the cached status survives.
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
    const { router } = renderRoute("/", qc);
    expect(await screen.findByRole("status")).toHaveTextContent("amfi: offline");

    await userEvent.click(screen.getByRole("button", { name: "Refresh prices" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Stored 9 prices"));
    await router.navigate("/holdings");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Refresh prices" }))
      .not.toBeInTheDocument());
    await router.navigate("/");

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Stored 9 prices"));
    expect(screen.getByRole("status")).not.toHaveTextContent("Warning:");
    qc.clear();
  });

  it("does not show an older report next to a failed press's error after returning", async () => {
    let status = { running: false, last_report: { ...f.fetchReport, prices_written: 3 } };
    server.use(
      http.get(`${API}/prices/refresh-status`, () => HttpResponse.json(status)),
      http.post(`${API}/prices/fetch`, () => {
        status = { running: false, last_report: { ...f.fetchReport, prices_written: 0,
                                                  failures: ["ConnectError: offline"] } };
        return HttpResponse.json({ detail: "boom" }, { status: 500 });
      }),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
    const { router } = renderRoute("/", qc);
    expect(await screen.findByRole("status")).toHaveTextContent("Stored 3 prices");

    await userEvent.click(screen.getByRole("button", { name: "Refresh prices" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
    await router.navigate("/holdings");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Refresh prices" }))
      .not.toBeInTheDocument());
    await router.navigate("/");

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("ConnectError: offline"));
    qc.clear();
  });

  it("asks for a year of history by default and the chosen range after a click", async () => {
    const seen = captureValuationRequests();
    renderRoute("/");

    await waitFor(() => expect(seen).toContain("?from=2025-10-07&to=2026-10-07"));
    await userEvent.click(within(screen.getByRole("group", { name: "Range" })).getByRole("button", { name: "3M" }));

    await waitFor(() => expect(seen).toContain("?from=2026-07-07&to=2026-10-07"));
    expect(screen.getByRole("button", { name: "3M" })).toHaveAttribute("aria-pressed", "true");
  });

  it("names the All range button", async () => {
    renderRoute("/");

    const range = await screen.findByRole("group", { name: "Range" });
    expect(within(range).getByRole("button", { name: "All" })).toBeInTheDocument();
  });

  it("says there is no valuation history when the series is empty", async () => {
    server.use(http.get(`${API}/valuations`, () => HttpResponse.json([])));
    renderRoute("/");

    expect(await screen.findByText("No valuation history yet")).toBeInTheDocument();
  });

  it("lists the allocation with value and weight", async () => {
    renderRoute("/");

    const legend = await screen.findByRole("list", { name: "Allocation" });
    expect(within(legend).getByText("Equity")).toBeInTheDocument();
    expect(within(legend).getByText("₹4,83,090.00")).toBeInTheDocument();
    expect(within(legend).getByText("78.20%")).toBeInTheDocument();
  });

  it("invites a first transaction when there are no holdings", async () => {
    server.use(http.get(`${API}/portfolio/summary`, () =>
      HttpResponse.json({ ...f.summary, positions: 0, market_value: "0.00", cost_basis: "0.00",
                          unrealized_gain: "0.00", unrealized_gain_pct: null, by_asset_class: [] })));
    renderRoute("/");

    expect(await screen.findByText("No holdings yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add a transaction" })).toHaveAttribute("href", "/transactions");
  });

  it("shows a dash, never ₹0, when every holding is unpriced", async () => {
    server.use(http.get(`${API}/portfolio/summary`, () =>
      HttpResponse.json({ ...f.summary, positions: 3, unpriced: 3, latest_price_date: null,
                          market_value: "0.00", unrealized_gain: "0.00", unrealized_gain_pct: null,
                          by_asset_class: [] })));
    renderRoute("/");

    expect(await screen.findByTestId("net-worth")).toHaveTextContent("—");
    expect(screen.getByTestId("net-worth")).not.toHaveTextContent("₹");
    expect(screen.getByTestId("unrealized-gain")).toHaveTextContent("—");
    expect(screen.getByTestId("unrealized-gain")).not.toHaveTextContent("₹");
    expect(screen.getByTestId("unrealized-gain").closest("section")).toHaveTextContent(/^Total P&L—$/);
    expect(screen.getByTestId("invested")).toHaveTextContent("₹4,60,172.58");
    expect(document.body).not.toHaveTextContent("₹0.00");
    expect(screen.getByRole("main")).not.toHaveTextContent("%");
    const allocation = screen.getByRole("heading", { name: "Allocation" }).closest("section");
    expect(allocation).toHaveTextContent("No prices yet");
    expect(screen.queryByText("No holdings yet")).not.toBeInTheDocument();
  });

  it("still shows figures when only some holdings are unpriced", async () => {
    server.use(http.get(`${API}/portfolio/summary`, () =>
      HttpResponse.json({ ...f.summary, unpriced: 1 })));
    renderRoute("/");

    expect(await screen.findByTestId("net-worth")).toHaveTextContent("₹6,17,791.59");
    expect(screen.getByRole("list", { name: "Allocation" })).toBeInTheDocument();
  });

  it("shows the API's error with a retry", async () => {
    server.use(http.get(`${API}/portfolio/summary`, () =>
      HttpResponse.json({ detail: "database unavailable" }, { status: 503 })));
    renderRoute("/");

    expect(await screen.findByRole("alert")).toHaveTextContent("database unavailable");
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});
