import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

const rowIds = (table: HTMLElement) =>
  within(table).getAllByRole("link").map((a) => a.getAttribute("href"));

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
    expect(hdfc).toHaveTextContent("28.64%");
  });

  it("sorts within a group when a column header is clicked, then reverses", async () => {
    renderRoute("/holdings");
    const equity = await screen.findByRole("table", { name: "Equity holdings" });

    await userEvent.click(within(equity).getByRole("button", { name: "Gain %" }));
    expect(rowIds(equity)).toEqual(["/instruments/HDFCBANK", "/instruments/INFY"]);
    expect(within(equity).getByRole("columnheader", { name: "Gain %" })).toHaveAttribute("aria-sort", "ascending");

    await userEvent.click(within(equity).getByRole("button", { name: "Gain %" }));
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

  it("flags an adjusted price", async () => {
    server.use(http.get(`${API}/holdings`, () =>
      HttpResponse.json([{ ...f.holdings[1], stale: true, price_adjusted: true }])));
    renderRoute("/holdings");

    const row = within(await screen.findByRole("table", { name: "Equity holdings" }))
      .getByRole("row", { name: /HDFC Bank/ });
    expect(within(row).getByText("adjusted")).toHaveAttribute("title", expect.stringContaining("bonus or split"));
    expect(within(row).queryByText("stale")).not.toBeInTheDocument();
  });

  it("expands a row to its open lots", async () => {
    renderRoute("/holdings");
    const equity = await screen.findByRole("table", { name: "Equity holdings" });

    await userEvent.click(within(equity).getByRole("button", { name: "Show lots for HDFC Bank" }));

    const lots = await screen.findByRole("table", { name: "Open lots" });
    expect(within(lots).getAllByRole("row")).toHaveLength(3);   // header + 2 lots
    expect(within(lots).getByText("bonus")).toBeInTheDocument();
    expect(within(lots).getByText("₹1,650.00")).toBeInTheDocument();
  });

  it("invites a first transaction when there are no holdings", async () => {
    server.use(http.get(`${API}/holdings`, () => HttpResponse.json([])));
    renderRoute("/holdings");

    expect(await screen.findByText("No holdings yet")).toBeInTheDocument();
  });
});
