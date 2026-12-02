import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

const [zerodha, kuvera] = f.accountSummaries;
const dormant = { ...kuvera, account_id: "OLD", name: "Old Broker", institution: "Old", is_active: false,
  holdings: 0, market_value: "0.00", cost_basis: "0.00", unrealized_gain: "0.00", unrealized_gain_pct: null };

describe("Accounts", () => {
  it("accounts lists every account with inactive last", async () => {
    server.use(http.get(`${API}/portfolio/accounts`, () => HttpResponse.json([zerodha, kuvera, dormant])));
    renderRoute("/accounts");

    const table = await screen.findByRole("table", { name: "Accounts" });
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(
      ["Account", "Institution", "Type", "Holdings", "Current value", "Invested", "P&L", "Day %"]);
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((r) => within(r).getAllByRole("link")[0].getAttribute("href")))
      .toEqual(["/accounts/ZERODHA", "/accounts/KUVERA", "/accounts/OLD"]);
    expect(rows[0]).toHaveTextContent("₹4,83,090.00");
    expect(rows[2]).toHaveTextContent("Inactive");
    expect(rows[2]).not.toHaveTextContent("₹");
  });

  it("account page shows only its holdings and transactions", async () => {
    const seen: string[] = [];
    server.use(http.get(`${API}/transactions`, ({ request }) => {
      seen.push(new URL(request.url).search);
      return HttpResponse.json(f.transactions);
    }));
    renderRoute("/accounts/KUVERA");

    expect(await screen.findByRole("heading", { name: "Kuvera", level: 1 })).toBeInTheDocument();
    const holdings = await screen.findByRole("table", { name: "Kuvera holdings" });
    expect(within(holdings).getByRole("link", { name: /HDFC Flexi Cap/ })).toBeInTheDocument();
    expect(within(holdings).queryByRole("link", { name: "Infosys" })).not.toBeInTheDocument();
    await screen.findByRole("table", { name: "Ledger" });
    expect(seen).toContain("?account_id=KUVERA");
    expect(within(screen.getByText("Current value", { selector: "p" }).closest("section")!).getByText("₹1,34,701.59")).toBeInTheDocument();
    expect(within(holdings).queryByRole("columnheader", { name: "Account" })).not.toBeInTheDocument();
  });

  it("account page shows a dash for a null day change", async () => {
    renderRoute("/accounts/KUVERA");

    const stat = (await screen.findByText("Day's change")).closest("section")!;
    expect(stat).toHaveTextContent("—");
  });

  it("account page tones a positive day change as a gain", async () => {
    server.use(http.get(`${API}/portfolio/accounts`, () => HttpResponse.json([
      { ...kuvera, day_change: "250.00", day_change_pct: "0.19" }, zerodha])));
    renderRoute("/accounts/KUVERA");

    const stat = (await screen.findByText("Day's change")).closest("section")!;
    expect(within(stat).getByText("+₹250.00")).toHaveClass("text-gain");
    expect(within(stat).getByText("+0.19%")).toHaveClass("text-gain");
  });

  it("back from account goes to Accounts", async () => {
    const { router } = renderRoute("/accounts");
    await userEvent.click(await within(await screen.findByRole("table", { name: "Accounts" })).findByRole("link", { name: "Kuvera" }));
    await screen.findByRole("heading", { name: "Kuvera", level: 1 });

    await userEvent.click(screen.getByRole("button", { name: "Back to Accounts" }));

    expect(await screen.findByRole("table", { name: "Accounts" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/accounts");
  });

  it("back from an account opened on the Holdings page names Holdings", async () => {
    renderRoute("/holdings");
    const table = await screen.findByRole("table", { name: "Equity holdings" });
    await userEvent.click(within(table).getAllByRole("link", { name: "Zerodha" })[0]);
    await screen.findByRole("heading", { name: "Zerodha", level: 1 });

    expect(screen.getByRole("button", { name: "Back to Holdings" })).toBeInTheDocument();
  });

  it("back from an account opened on an instrument page names that instrument", async () => {
    renderRoute("/instruments/HDFCBANK");
    const position = await screen.findByRole("table", { name: "Position" });
    await userEvent.click(within(position).getByRole("link", { name: "Zerodha" }));
    await screen.findByRole("heading", { name: "Zerodha", level: 1 });

    expect(screen.getByRole("button", { name: "Back to HDFC Bank" })).toBeInTheDocument();
  });

  it("shows a dash, not zero, for an account whose holdings are all unpriced", async () => {
    server.use(http.get(`${API}/portfolio/accounts`, () => HttpResponse.json([
      { ...kuvera, unpriced: 1, market_value: "0.00", unrealized_gain: "0.00" }])));
    renderRoute("/accounts");

    const row = within(await screen.findByRole("table", { name: "Accounts" })).getAllByRole("row")[1];
    expect(row).not.toHaveTextContent("₹0.00");
    expect(row).toHaveTextContent("—");
  });

  it("links an unknown account back to Accounts", async () => {
    renderRoute("/accounts/NOPE");

    expect(await screen.findByRole("heading", { name: "Account not found" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Accounts" })).toHaveAttribute("href", "/accounts");
  });
});
