import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { rangeStart, todayInIndia } from "../../src/lib/dates";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

describe("Instrument detail", () => {
  it("shows the instrument, its latest close and identifiers", async () => {
    renderRoute("/instruments/HDFCBANK");

    expect(await screen.findByRole("heading", { level: 1, name: "HDFC Bank" })).toBeInTheDocument();
    expect(screen.getByText(/INE040A01034/)).toBeInTheDocument();
    expect(await screen.findByText(/₹737\.25/)).toBeInTheDocument();
  });

  it("says which source the latest close came from", async () => {
    renderRoute("/instruments/HDFCBANK");

    expect(await screen.findByText(/Source: NSE/)).toBeInTheDocument();
  });

  it("names BSE when the latest close came from BSE's file", async () => {
    server.use(http.get(`${API}/prices/:id`, () => HttpResponse.json([
      { ...f.prices[0], source: "nse-udiff" },
      { ...f.prices[1], source: "bse-udiff" },
    ])));
    renderRoute("/instruments/HDFCBANK");

    expect(await screen.findByText(/Source: BSE/)).toBeInTheDocument();
  });

  it("lists corporate actions in words and trades with price", async () => {
    renderRoute("/instruments/HDFCBANK");

    const txns = await screen.findByRole("table", { name: "Transactions" });
    expect(within(txns).getByRole("row", { name: /Bonus/ })).toHaveTextContent("1 new per 1 held");
    expect(within(txns).getByRole("row", { name: /Sell/ })).toHaveTextContent("300 @ ₹2,012.20");
  });

  it("shows the position and open lots", async () => {
    renderRoute("/instruments/HDFCBANK");

    expect(await screen.findByRole("table", { name: "Open lots" })).toBeInTheDocument();
    const position = await screen.findByRole("table", { name: "Position" });
    expect(within(position).getByText("₹1,76,940.00")).toBeInTheDocument();
  });

  it("names the account of each open lot, since the card spans every account", async () => {
    renderRoute("/instruments/HDFCBANK");

    const lots = await screen.findByRole("table", { name: "Open lots" });
    expect(within(lots).getByRole("columnheader", { name: "Account" })).toBeInTheDocument();
    expect(await within(lots).findAllByText("Zerodha")).toHaveLength(2);
    expect(within(lots).queryByText("ZERODHA")).not.toBeInTheDocument();
  });

  it("asks only for this instrument's transactions", async () => {
    const seen: string[] = [];
    server.use(http.get(`${API}/transactions`, ({ request }) => {
      seen.push(new URL(request.url).search);
      return HttpResponse.json(f.transactions);
    }));
    renderRoute("/instruments/HDFCBANK");

    await screen.findByRole("table", { name: "Transactions" });
    expect(seen.length).toBeGreaterThan(0);
    expect(seen.every((search) => search === "?instrument_id=HDFCBANK")).toBe(true);
  });

  describe("phone width", () => {
    it("stacks the position per account, with a dash instead of ₹0 when unpriced", async () => {
      server.use(http.get(`${API}/holdings`, () => HttpResponse.json([{
        ...f.holdings[1], price: null, price_date: null, market_value: null,
        unrealized_gain: null, unrealized_gain_pct: null, weight_pct: null,
      }])));
      renderRoute("/instruments/HDFCBANK");

      const phone = await screen.findByRole("list", { name: "Position (phone)" });
      expect(phone).toHaveTextContent("Zerodha");
      expect(phone).toHaveTextContent("240");
      expect(phone).toHaveTextContent("no price");
      expect(phone).toHaveTextContent("—");
      expect(phone).not.toHaveTextContent("₹0.00");
    });

    it("shows a priced position's value and signed gain", async () => {
      renderRoute("/instruments/HDFCBANK");

      const phone = await screen.findByRole("list", { name: "Position (phone)" });
      expect(phone).toHaveTextContent("Zerodha");
      expect(phone).toHaveTextContent("₹1,76,940.00");
      expect(phone).toHaveTextContent("-₹21,060.00");
    });

    it("stacks the transactions, with corporate actions in words and reversal badges", async () => {
      const reversed = { ...f.transactions[2], reversed_by: "t-mirror" };
      server.use(http.get(`${API}/transactions`, () => HttpResponse.json([f.transactions[0], reversed])));
      renderRoute("/instruments/HDFCBANK");

      const phone = await screen.findByRole("list", { name: "Transactions (phone)" });
      const items = within(phone).getAllByRole("listitem");
      expect(items[0]).toHaveTextContent("Bonus");
      expect(items[0]).toHaveTextContent("1 new per 1 held");
      expect(items[1]).toHaveTextContent("reversed");
    });
  });

  it("asks for the chosen range of prices", async () => {
    const seen: string[] = [];
    server.use(http.get(`${API}/prices/:id`, ({ request }) => {
      seen.push(new URL(request.url).search);
      return HttpResponse.json(f.prices);
    }));
    renderRoute("/instruments/HDFCBANK");

    await screen.findByRole("heading", { level: 1, name: "HDFC Bank" });
    await userEvent.click(within(screen.getByRole("group", { name: "Range" })).getByRole("button", { name: "5Y" }));

    await waitFor(() => expect(seen).toContain(`?from=${rangeStart("5Y", todayInIndia())}`));
  });

  it("shows the API's message for an unknown instrument", async () => {
    renderRoute("/instruments/NOPE");

    expect(await screen.findByRole("alert")).toHaveTextContent("instrument not found");
  });

  it("shows the last close, with its date, for an instrument that is not held", async () => {
    server.use(http.get(`${API}/holdings`, () => HttpResponse.json([])));
    renderRoute("/instruments/HDFCBANK");

    const asOf = await screen.findByText(/as of 06 Oct 2026/);
    expect(asOf).toHaveTextContent("₹737.25");
    expect(screen.getByText("Not currently held.")).toBeInTheDocument();
  });

  it("shows a dash when there is no price anywhere", async () => {
    server.use(
      http.get(`${API}/holdings`, () => HttpResponse.json([])),
      http.get(`${API}/prices/:id`, () => HttpResponse.json([])),
    );
    renderRoute("/instruments/HDFCBANK");

    expect(await screen.findByText("No prices in this range")).toBeInTheDocument();
    expect(screen.queryByText(/as of/)).not.toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("shows cash events as an amount, not as a quantity at a price", async () => {
    const dividend = { ...f.transactions[1], id: "t-div", txn_type: "DIVIDEND", trade_date: "2026-06-01",
      quantity: "0.0000", price: "0.0000", gross_amount: "5000.00", net_amount: "4500.00" };
    server.use(http.get(`${API}/transactions`, () => HttpResponse.json([dividend, ...f.transactions])));
    renderRoute("/instruments/HDFCBANK");

    const txns = await screen.findByRole("table", { name: "Transactions" });
    const row = within(txns).getByRole("row", { name: /Dividend/ });
    expect(row).toHaveTextContent("₹5,000.00");
    expect(row).not.toHaveTextContent("0 @");
  });

  it("marks reversed trades and their reversals", async () => {
    const reversed = { ...f.transactions[2], reversed_by: "t-mirror" };
    const mirror = { ...f.transactions[2], id: "t-mirror", txn_type: "SELL", reverses_txn_id: "t-buy",
      trade_date: "2023-08-09" };
    server.use(http.get(`${API}/transactions`, () => HttpResponse.json([mirror, reversed])));
    renderRoute("/instruments/HDFCBANK");

    const txns = await screen.findByRole("table", { name: "Transactions" });
    expect(within(txns).getByRole("row", { name: /Buy/ })).toHaveTextContent("reversed");
    expect(within(txns).getByRole("row", { name: /Sell/ })).toHaveTextContent("reversal");
  });

  it("shows a placeholder, not a dash, while the latest close is still loading", async () => {
    server.use(
      http.get(`${API}/holdings`, async () => { await delay(150); return HttpResponse.json([]); }),
      http.get(`${API}/prices/:id`, async () => { await delay(150); return HttpResponse.json(f.prices); }),
    );
    renderRoute("/instruments/HDFCBANK");

    await screen.findByRole("heading", { level: 1, name: "HDFC Bank" });
    expect(screen.queryByText("—")).not.toBeInTheDocument();
    expect(await screen.findByText(/as of 06 Oct 2026/)).toBeInTheDocument();
  });

  it("shows a dash in details for a non-cash row with no quantity", async () => {
    const fee = { ...f.transactions[1], id: "t-fee", txn_type: "FEE", quantity: "0.0000", price: "0.0000",
      gross_amount: "0.00", net_amount: "-12.00" };
    server.use(http.get(`${API}/transactions`, () => HttpResponse.json([fee])));
    renderRoute("/instruments/HDFCBANK");

    const row = within(await screen.findByRole("table", { name: "Transactions" })).getByRole("row", { name: /Fee/ });
    expect(row).toHaveTextContent("—");
    expect(row).not.toHaveTextContent("0 @");
  });

  it("draws two identical same-day trades without a duplicate-key warning", async () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    const buy = { ...f.transactions[2], trade_date: "2026-10-06", quantity: "10.0000", price: "730.0000" };
    server.use(http.get(`${API}/transactions`, () =>
      HttpResponse.json([{ ...buy, id: "t-a" }, { ...buy, id: "t-b" }])));
    renderRoute("/instruments/HDFCBANK");

    await screen.findByRole("table", { name: "Transactions" });
    await screen.findByText(/as of 06 Oct 2026/);
    await waitFor(() => expect(document.querySelectorAll(".recharts-reference-dot")).toHaveLength(2));
    expect(spy.mock.calls.filter((c) => String(c[0]).includes("same key"))).toEqual([]);
    spy.mockRestore();
  });

  it("draws no marker for a trade older than the first price shown", async () => {
    const early = { ...f.transactions[2], trade_date: "2026-10-01" };
    server.use(http.get(`${API}/transactions`, () => HttpResponse.json([early])));
    renderRoute("/instruments/HDFCBANK");

    await screen.findByRole("table", { name: "Transactions" });
    await screen.findByText(/as of 06 Oct 2026/);
    await waitFor(() => expect(document.querySelectorAll(".recharts-line").length).toBeGreaterThan(0));
    expect(document.querySelectorAll(".recharts-reference-dot")).toHaveLength(0);
  });

  it("instrument back goes to the page it came from", async () => {
    const { router } = renderRoute("/accounts/ZERODHA");
    const link = await within(await screen.findByRole("table", { name: "Zerodha holdings" })).findByRole("link", { name: "HDFC Bank" });
    await userEvent.click(link);
    await screen.findByRole("heading", { level: 1, name: "HDFC Bank" });

    expect(screen.getByRole("button", { name: "Back to Zerodha" })).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "Breadcrumb" })).getByRole("link", { name: "Zerodha" }))
      .toHaveAttribute("href", "/accounts/ZERODHA");
    await userEvent.click(screen.getByRole("button", { name: "Back to Zerodha" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Zerodha" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/accounts/ZERODHA");
  });

  it("defaults the parent to Holdings", async () => {
    renderRoute("/instruments/HDFCBANK");
    await screen.findByRole("heading", { level: 1, name: "HDFC Bank" });

    expect(screen.getByRole("button", { name: "Back to Holdings" })).toBeInTheDocument();
  });

  it("header shows exchange and asset class pills", async () => {
    renderRoute("/instruments/HDFCBANK");
    await screen.findByRole("heading", { level: 1, name: "HDFC Bank" });

    const main = screen.getByRole("main");
    expect(within(main).getByText("NSE")).toBeInTheDocument();
    expect(within(main).getByText("Equity")).toBeInTheDocument();
  });

  it("instrument header shows day change", async () => {
    server.use(http.get(`${API}/holdings`, () => HttpResponse.json([
      { ...f.holdings[1], prev_close: "730.1000", day_change: "1800.00", day_change_pct: "1.02" },
    ])));
    renderRoute("/instruments/HDFCBANK");

    const change = await screen.findByText(/\+₹1,800\.00 \(\+1\.02%\)/);
    expect(change).toHaveClass("text-gain");
  });

  it("links position accounts to the account page", async () => {
    renderRoute("/instruments/HDFCBANK");

    const position = await screen.findByRole("table", { name: "Position" });
    expect(within(position).getByRole("link", { name: "Zerodha" })).toHaveAttribute("href", "/accounts/ZERODHA");
  });

  describe("an index", () => {
    const nifty = { id: "NIFTY50", isin: null, symbol: "Nifty 50", exchange: "INDEX", amfi_scheme_code: null,
      name: "NIFTY 50", asset_class: "EQUITY", valuation_method: "MARKET_PRICE" };

    it("index instrument shows no position cards", async () => {
      server.use(http.get(`${API}/instruments/NIFTY50`, () => HttpResponse.json(nifty)));
      renderRoute("/instruments/NIFTY50");

      await screen.findByRole("heading", { level: 1, name: "NIFTY 50" });
      expect(screen.queryByRole("heading", { name: "Position" })).not.toBeInTheDocument();
      expect(screen.queryByRole("heading", { name: "Open lots" })).not.toBeInTheDocument();
      expect(screen.queryByRole("heading", { name: "Transactions" })).not.toBeInTheDocument();
      expect(screen.getByRole("group", { name: "Range" })).toBeInTheDocument();
    });

    it("takes the day change from the ticker", async () => {
      server.use(http.get(`${API}/instruments/NIFTY50`, () => HttpResponse.json(nifty)));
      renderRoute("/instruments/NIFTY50");

      const change = await within(screen.getByRole("main")).findByText("+120.00 (+0.50%)");
      expect(change).toHaveClass("text-gain");
    });

    it("shows the close in points, without a rupee sign", async () => {
      server.use(http.get(`${API}/instruments/NIFTY50`, () => HttpResponse.json(nifty)));
      renderRoute("/instruments/NIFTY50");

      await screen.findByText("+120.00 (+0.50%)");
      expect(screen.getByRole("main")).not.toHaveTextContent("₹");
    });
  });
});
