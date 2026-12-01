import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

const rowIds = (table: HTMLElement) =>
  within(table).getAllByRole("link").map((a) => a.getAttribute("href"))
    .filter((h) => h?.startsWith("/instruments/"));

describe("Holdings", () => {
  it("groups by asset class with subtotals", async () => {
    renderRoute("/holdings");

    const equity = await screen.findByRole("table", { name: "Equity holdings" });
    expect(rowIds(equity)).toEqual(["/instruments/INFY", "/instruments/HDFCBANK"]);
    const heading = screen.getByRole("heading", { name: /Equity/ });
    expect(heading).toHaveTextContent("₹4,83,090.00");
    expect(heading).toHaveTextContent("78.20%");
    expect(screen.getByRole("table", { name: "Hybrid holdings" })).toBeInTheDocument();
  });

  it("formats each row and colours losses", async () => {
    renderRoute("/holdings");

    const equity = await screen.findByRole("table", { name: "Equity holdings" });
    const hdfc = within(equity).getByRole("row", { name: /HDFC Bank/ });
    expect(hdfc).toHaveTextContent("240");
    expect(hdfc).toHaveTextContent("₹1,76,940.00");
    expect(hdfc).toHaveTextContent("-₹21,060.00");
    expect(hdfc).toHaveTextContent("-10.64%");
    expect(hdfc).toHaveTextContent("₹737.25");
    expect(hdfc).toHaveTextContent("06 Oct 2026");
  });

  it("lists the columns in order", async () => {
    renderRoute("/holdings");

    const equity = await screen.findByRole("table", { name: "Equity holdings" });
    const heads = within(equity).getAllByRole("columnheader").map((h) => h.textContent);
    expect(heads).toEqual(["", "Instrument", "Account", "Qty", "Avg cost", "LTP", "Current value", "P&L", "P&L %", "Day %"]);
  });

  it("links the account cell and shows the average cost", async () => {
    server.use(http.get(`${API}/holdings`, () =>
      HttpResponse.json([{ ...f.holdings[1], avg_cost: "825.0000" }])));
    renderRoute("/holdings");

    const row = within(await screen.findByRole("table", { name: "Equity holdings" }))
      .getByRole("row", { name: /HDFC Bank/ });
    expect(within(row).getByRole("link", { name: "Zerodha" })).toHaveAttribute("href", "/accounts/ZERODHA");
    expect(row).toHaveTextContent("₹825.00");
  });

  it("holdings shows Day % per row", async () => {
    server.use(http.get(`${API}/holdings`, () => HttpResponse.json([
      { ...f.holdings[1], prev_close: "730.1000", day_change: "1716.00", day_change_pct: "0.98" },
    ])));
    renderRoute("/holdings");

    const row = within(await screen.findByRole("table", { name: "Equity holdings" }))
      .getByRole("row", { name: /HDFC Bank/ });
    expect(within(row).getByText("+0.98%")).toHaveClass("text-gain");
    const phone = within(screen.getByRole("list", { name: "Equity holdings (phone)" }));
    expect(phone.getByRole("listitem")).toHaveTextContent("Day +0.98%");
  });

  it("shows a dash when day change is null", async () => {
    renderRoute("/holdings");

    const row = within(await screen.findByRole("table", { name: "Equity holdings" }))
      .getByRole("row", { name: /HDFC Bank/ });
    const cells = within(row).getAllByRole("cell");
    expect(cells[cells.length - 1]).toHaveTextContent("—");
  });

  it("sorts within a group when a column header is clicked, then reverses", async () => {
    renderRoute("/holdings");
    const equity = await screen.findByRole("table", { name: "Equity holdings" });

    await userEvent.click(within(equity).getByRole("button", { name: "P&L %" }));
    expect(rowIds(equity)).toEqual(["/instruments/HDFCBANK", "/instruments/INFY"]);
    expect(within(equity).getByRole("columnheader", { name: "P&L %" })).toHaveAttribute("aria-sort", "ascending");

    await userEvent.click(within(equity).getByRole("button", { name: "P&L %" }));
    expect(rowIds(equity)).toEqual(["/instruments/INFY", "/instruments/HDFCBANK"]);
  });

  it("shows a dash and a badge for an unpriced holding, never ₹0", async () => {
    server.use(http.get(`${API}/holdings`, () => HttpResponse.json([{
      ...f.holdings[1], price: null, price_date: null, market_value: null,
      unrealized_gain: null, unrealized_gain_pct: null, weight_pct: null,
    }])));
    renderRoute("/holdings");

    const row = within(await screen.findByRole("table", { name: "Equity holdings" }))
      .getByRole("row", { name: /HDFC Bank/ });
    expect(row).toHaveTextContent("no price");
    expect(row).toHaveTextContent("—");
    expect(row).not.toHaveTextContent("₹0.00");
  });

  it("shows a mutual fund's NAV at four decimals", async () => {
    server.use(http.get(`${API}/holdings`, () => HttpResponse.json([{ ...f.holdings[2], price: "45.6789" }])));
    renderRoute("/holdings");

    const row = within(await screen.findByRole("table", { name: "Hybrid holdings" }))
      .getByRole("row", { name: /HDFC Flexi/ });
    expect(row).toHaveTextContent("₹45.6789");
  });

  it("flags an adjusted price", async () => {
    server.use(http.get(`${API}/holdings`, () =>
      HttpResponse.json([{ ...f.holdings[1], stale: true, price_adjusted: true }])));
    renderRoute("/holdings");

    const row = within(await screen.findByRole("table", { name: "Equity holdings" }))
      .getByRole("row", { name: /HDFC Bank/ });
    expect(within(row).getByText("adjusted")).toHaveAttribute("title", expect.stringContaining("bonus or split"));
    expect(within(row).queryByText("stale")).not.toBeInTheDocument();
  });

  it("flags a stale price with its age, and nothing else", async () => {
    server.use(http.get(`${API}/holdings`, () =>
      HttpResponse.json([{ ...f.holdings[1], stale: true, price_adjusted: false }])));
    renderRoute("/holdings");

    const row = within(await screen.findByRole("table", { name: "Equity holdings" }))
      .getByRole("row", { name: /HDFC Bank/ });
    expect(within(row).getByText("stale")).toHaveAttribute("title", expect.stringContaining("5 days"));
    expect(within(row).queryByText("adjusted")).not.toBeInTheDocument();
  });

  it("expands a row to its open lots", async () => {
    renderRoute("/holdings");
    const equity = await screen.findByRole("table", { name: "Equity holdings" });

    await userEvent.click(within(equity).getByRole("button", { name: "Show lots for HDFC Bank" }));

    const lots = await screen.findByRole("table", { name: "Open lots" });
    expect(within(lots).getAllByRole("row")).toHaveLength(3);   // header + 2 lots
    expect(within(lots).getByText("bonus")).toBeInTheDocument();
    expect(within(lots).getByText("₹1,650.00")).toBeInTheDocument();
    expect(within(lots).queryByRole("columnheader", { name: "Account" })).not.toBeInTheDocument();
  });

  it("gives the phone lots toggle a 44px touch target", async () => {
    renderRoute("/holdings");
    const cards = await screen.findByRole("list", { name: "Equity holdings (phone)" });

    expect(within(cards).getByRole("button", { name: "Show lots for HDFC Bank" })).toHaveClass("min-h-11", "min-w-11");
  });

  it("hides the lots again on a second click", async () => {
    renderRoute("/holdings");
    const equity = await screen.findByRole("table", { name: "Equity holdings" });

    await userEvent.click(within(equity).getByRole("button", { name: "Show lots for HDFC Bank" }));
    expect(await screen.findByRole("table", { name: "Open lots" })).toBeInTheDocument();
    await userEvent.click(within(equity).getByRole("button", { name: "Hide lots for HDFC Bank" }));

    expect(screen.queryByRole("table", { name: "Open lots" })).not.toBeInTheDocument();
  });

  it("asks for the lots of that instrument in that account only", async () => {
    const seen: URLSearchParams[] = [];
    server.use(http.get(`${API}/lots`, ({ request }) => {
      seen.push(new URL(request.url).searchParams);
      return HttpResponse.json(f.lots);
    }));
    renderRoute("/holdings");
    const equity = await screen.findByRole("table", { name: "Equity holdings" });

    await userEvent.click(within(equity).getByRole("button", { name: "Show lots for HDFC Bank" }));

    await screen.findByRole("table", { name: "Open lots" });
    expect(seen).toHaveLength(1);
    expect(seen[0].get("instrument_id")).toBe("HDFCBANK");
    expect(seen[0].get("account_id")).toBe("ZERODHA");
  });

  describe("phone list", () => {
    it("shows each price with its date", async () => {
      renderRoute("/holdings");

      const phone = await screen.findByRole("list", { name: "Equity holdings (phone)" });
      const hdfc = within(phone).getAllByRole("listitem").find((li) => li.textContent?.includes("HDFC Bank"));
      expect(hdfc).toHaveTextContent("₹737.25 on 06 Oct 2026");
    });

    it("shows a dash and a badge for an unpriced holding, never ₹0", async () => {
      server.use(http.get(`${API}/holdings`, () => HttpResponse.json([{
        ...f.holdings[1], price: null, price_date: null, market_value: null,
        unrealized_gain: null, unrealized_gain_pct: null, weight_pct: null,
      }])));
      renderRoute("/holdings");

      const phone = await screen.findByRole("list", { name: "Equity holdings (phone)" });
      expect(phone).toHaveTextContent("no price");
      expect(phone).toHaveTextContent("—");
      expect(phone).not.toHaveTextContent("₹0.00");
    });

    it("expands a card to its open lots, and collapses it again", async () => {
      renderRoute("/holdings");
      const phone = await screen.findByRole("list", { name: "Equity holdings (phone)" });

      const toggle = within(phone).getByRole("button", { name: "Show lots for HDFC Bank" });
      expect(toggle).toHaveAttribute("aria-expanded", "false");
      await userEvent.click(toggle);

      const lots = await within(phone).findByRole("table", { name: "Open lots" });
      expect(within(lots).getAllByRole("row")).toHaveLength(3);
      expect(within(phone).getByRole("button", { name: "Hide lots for HDFC Bank" })).toHaveAttribute("aria-expanded", "true");

      await userEvent.click(within(phone).getByRole("button", { name: "Hide lots for HDFC Bank" }));
      expect(within(phone).queryByRole("table", { name: "Open lots" })).not.toBeInTheDocument();
    });
  });

  it("invites a first transaction when there are no holdings", async () => {
    server.use(http.get(`${API}/holdings`, () => HttpResponse.json([])));
    renderRoute("/holdings");

    expect(await screen.findByText("No holdings yet")).toBeInTheDocument();
  });
});
