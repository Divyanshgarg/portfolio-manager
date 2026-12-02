import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { TXN_TYPES } from "../../src/lib/enums";
import { txnTypeLabel } from "../../src/lib/labels";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

function capturePosts(path: string) {
  const bodies: unknown[] = [];
  server.use(http.post(`${API}${path}`, async ({ request }) => {
    bodies.push(await request.json());
    return HttpResponse.json(f.transactions[2], { status: 201 });
  }));
  return bodies;
}

describe("Transactions", () => {
  it("lists the ledger with names, not ids", async () => {
    renderRoute("/transactions");

    const ledger = await screen.findByRole("table", { name: "Ledger" });
    const bonus = within(ledger).getByRole("row", { name: /Bonus/ });
    expect(bonus).toHaveTextContent("HDFC Bank");
    expect(bonus).toHaveTextContent("Zerodha");
    expect(bonus).toHaveTextContent("1 new per 1 held");
  });

  it("filters through the API", async () => {
    const seen: string[] = [];
    server.use(http.get(`${API}/transactions`, ({ request }) => {
      seen.push(new URL(request.url).search);
      return HttpResponse.json(f.transactions);
    }));
    renderRoute("/transactions");
    await screen.findByRole("table", { name: "Ledger" });

    await userEvent.selectOptions(screen.getByLabelText("Filter by type"), "SELL");

    await waitFor(() => expect(seen.at(-1)).toBe("?txn_type=SELL"));
  });

  it("offers every transaction type in the type filter", async () => {
    const seen: string[] = [];
    server.use(http.get(`${API}/transactions`, ({ request }) => {
      seen.push(new URL(request.url).search);
      return HttpResponse.json(f.transactions);
    }));
    renderRoute("/transactions");
    await screen.findByRole("table", { name: "Ledger" });
    const filter = screen.getByLabelText("Filter by type");

    expect(within(filter).getAllByRole("option").map((o) => o.textContent))
      .toEqual(["All", ...TXN_TYPES.map(txnTypeLabel)]);
    expect(within(filter).getAllByRole("option")).toHaveLength(16);

    await userEvent.selectOptions(filter, "Merger in");

    await waitFor(() => expect(seen.at(-1)).toBe("?txn_type=MERGER_IN"));
  });

  it("books a buy with money sent as strings", async () => {
    const bodies = capturePosts("/transactions");
    renderRoute("/transactions");

    await userEvent.click(await screen.findByRole("button", { name: "New transaction" }));
    const dialog = screen.getByRole("dialog", { name: "New transaction" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Account"), "ZERODHA");
    await userEvent.selectOptions(within(dialog).getByLabelText("Instrument"), "INFY");
    await userEvent.type(within(dialog).getByLabelText("Trade date"), "2026-10-01");
    await userEvent.type(within(dialog).getByLabelText("Quantity"), "10");
    await userEvent.type(within(dialog).getByLabelText("Price"), "1500.50");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(bodies).toEqual([{
      account_id: "ZERODHA", instrument_id: "INFY", txn_type: "BUY", trade_date: "2026-10-01",
      notes: null, quantity: "10", price: "1500.50", fees: "0", taxes: "0",
    }]));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows only the fields the chosen type uses", async () => {
    renderRoute("/transactions");
    await userEvent.click(await screen.findByRole("button", { name: "New transaction" }));
    const dialog = screen.getByRole("dialog", { name: "New transaction" });

    await userEvent.selectOptions(within(dialog).getByLabelText("Type"), "DIVIDEND");

    expect(within(dialog).getByLabelText("Amount")).toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Quantity")).not.toBeInTheDocument();
  });

  it("shows validation errors without posting", async () => {
    const bodies = capturePosts("/transactions");
    renderRoute("/transactions");
    await userEvent.click(await screen.findByRole("button", { name: "New transaction" }));
    const dialog = screen.getByRole("dialog", { name: "New transaction" });

    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(within(dialog).getByLabelText("Account")).toHaveAccessibleDescription("Required");
    expect(bodies).toEqual([]);
  });

  it("shows the server's rejection inline and keeps the dialog open", async () => {
    server.use(http.post(`${API}/transactions`, () =>
      HttpResponse.json({ detail: "unknown instrument_id 'INFY'" }, { status: 400 })));
    renderRoute("/transactions");
    await userEvent.click(await screen.findByRole("button", { name: "New transaction" }));
    const dialog = screen.getByRole("dialog", { name: "New transaction" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Account"), "ZERODHA");
    await userEvent.selectOptions(within(dialog).getByLabelText("Instrument"), "INFY");
    await userEvent.type(within(dialog).getByLabelText("Trade date"), "2026-10-01");
    await userEvent.type(within(dialog).getByLabelText("Quantity"), "1");
    await userEvent.type(within(dialog).getByLabelText("Price"), "1");

    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("unknown instrument_id 'INFY'");
  });

  it("reverses with a reason", async () => {
    const bodies = capturePosts("/transactions/:id/reverse");
    renderRoute("/transactions");
    const ledger = await screen.findByRole("table", { name: "Ledger" });

    await userEvent.click(within(within(ledger).getByRole("row", { name: /Sell/ })).getByRole("button", { name: "Reverse" }));
    const dialog = screen.getByRole("dialog", { name: "Reverse transaction" });
    await userEvent.type(within(dialog).getByLabelText("Reason"), "wrong quantity");
    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm reversal" }));

    await waitFor(() => expect(bodies).toEqual([{ reason: "wrong quantity" }]));
  });

  it("gives Reverse a 44px-tall touch target on a phone", async () => {
    renderRoute("/transactions");
    const cards = await screen.findByRole("list", { name: "Ledger (phone)" });

    expect(within(cards).getAllByRole("button", { name: "Reverse" })[0]).toHaveClass("min-h-11", "md:min-h-0");
  });

  it("offers no Reverse on a reversed transaction or a reversing entry", async () => {
    server.use(http.get(`${API}/transactions`, () => HttpResponse.json([
      { ...f.transactions[2], id: "orig", reversed_by: "mirror" },
      { ...f.transactions[2], id: "mirror", reverses_txn_id: "orig", txn_type: "BUY" },
    ])));
    renderRoute("/transactions");

    const ledger = await screen.findByRole("table", { name: "Ledger" });
    expect(within(ledger).queryByRole("button", { name: "Reverse" })).not.toBeInTheDocument();
    expect(within(ledger).getByText("reversed")).toBeInTheDocument();
    expect(within(ledger).getByText("reversal")).toBeInTheDocument();
  });
  it("sends every filter under its own name", async () => {
    const seen: string[] = [];
    server.use(http.get(`${API}/transactions`, ({ request }) => {
      seen.push(new URL(request.url).search);
      return HttpResponse.json(f.transactions);
    }));
    renderRoute("/transactions");
    await screen.findByRole("table", { name: "Ledger" });

    await userEvent.selectOptions(screen.getByLabelText("Filter by account"), "ZERODHA");
    await userEvent.selectOptions(screen.getByLabelText("Filter by instrument"), "INFY");
    await userEvent.type(screen.getByLabelText("From"), "2026-01-01");
    await userEvent.type(screen.getByLabelText("To"), "2026-06-30");

    await waitFor(() => {
      const last = new URLSearchParams(seen.at(-1));
      expect(Object.fromEntries(last)).toEqual({
        account_id: "ZERODHA", instrument_id: "INFY", from: "2026-01-01", to: "2026-06-30",
      });
    });
  });

  it("does not offer an index to book against, but still filters by it", async () => {
    const nifty = { id: "NIFTY50", exchange: "INDEX", symbol: "Nifty 50", name: "Nifty 50", isin: null,
      amfi_scheme_code: null, asset_class: "EQUITY", valuation_method: "MARKET_PRICE" } as const;
    server.use(http.get(`${API}/instruments`, () => HttpResponse.json([...f.instruments, nifty])));
    renderRoute("/transactions");
    await userEvent.click(await screen.findByRole("button", { name: "New transaction" }));
    const dialog = screen.getByRole("dialog", { name: "New transaction" });

    await within(dialog).findByRole("option", { name: "Infosys" });
    expect(within(dialog).queryByRole("option", { name: "Nifty 50" })).not.toBeInTheDocument();
    expect(within(screen.getByLabelText("Filter by instrument")).getByRole("option", { name: "Nifty 50" }))
      .toHaveValue("NIFTY50");
  });

  it("shows every line of a multi-line rejection", async () => {
    server.use(http.post(`${API}/transactions`, () => HttpResponse.json({ detail: [
      { loc: ["body", "quantity"], msg: "must be greater than 0" },
      { loc: ["body", "price"], msg: "field required" },
    ] }, { status: 422 })));
    renderRoute("/transactions");
    await userEvent.click(await screen.findByRole("button", { name: "New transaction" }));
    const dialog = screen.getByRole("dialog", { name: "New transaction" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Account"), "ZERODHA");
    await userEvent.selectOptions(within(dialog).getByLabelText("Instrument"), "INFY");
    await userEvent.type(within(dialog).getByLabelText("Trade date"), "2026-10-01");
    await userEvent.type(within(dialog).getByLabelText("Quantity"), "1");
    await userEvent.type(within(dialog).getByLabelText("Price"), "1");

    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    const alert = await within(dialog).findByRole("alert");
    expect(alert).toHaveTextContent("quantity: must be greater than 0");
    expect(alert).toHaveTextContent("price: field required");
    expect(alert.textContent).toContain("\n");
    // jsdom applies no stylesheet, so the line break only renders if the class is there.
    expect(alert).toHaveClass("whitespace-pre-line");
  });

  it("requires a reason to reverse, and posts nothing without one", async () => {
    const bodies = capturePosts("/transactions/:id/reverse");
    renderRoute("/transactions");
    const ledger = await screen.findByRole("table", { name: "Ledger" });
    await userEvent.click(within(within(ledger).getByRole("row", { name: /Sell/ })).getByRole("button", { name: "Reverse" }));
    const dialog = screen.getByRole("dialog", { name: "Reverse transaction" });

    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm reversal" }));

    expect(within(dialog).getByLabelText("Reason")).toHaveAccessibleDescription("Required");
    expect(bodies).toEqual([]);
  });

  it("closes the reverse dialog once the reversal is booked", async () => {
    capturePosts("/transactions/:id/reverse");
    renderRoute("/transactions");
    const ledger = await screen.findByRole("table", { name: "Ledger" });
    await userEvent.click(within(within(ledger).getByRole("row", { name: /Sell/ })).getByRole("button", { name: "Reverse" }));
    const dialog = screen.getByRole("dialog", { name: "Reverse transaction" });
    await userEvent.type(within(dialog).getByLabelText("Reason"), "wrong quantity");

    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm reversal" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows an interest row's gross amount even though its quantity is zero", async () => {
    const interest = { ...f.transactions[1], id: "t-int", txn_type: "INTEREST", quantity: "0", price: "0",
      gross_amount: "1250.00", net_amount: "1125.00" };
    server.use(http.get(`${API}/transactions`, () => HttpResponse.json([interest])));
    renderRoute("/transactions");

    const row = within(await screen.findByRole("table", { name: "Ledger" })).getByRole("row", { name: /Interest/ });
    expect(row).toHaveTextContent("₹1,250.00");
    expect(row).not.toHaveTextContent("—");
  });

  it("transactions can be filtered by account", async () => {
    const seen: string[] = [];
    server.use(http.get(`${API}/transactions`, ({ request }) => {
      seen.push(new URL(request.url).search);
      return HttpResponse.json(f.transactions);
    }));
    renderRoute("/transactions");
    await screen.findByRole("table", { name: "Ledger" });
    const filter = screen.getByLabelText("Filter by account");
    await within(filter).findByRole("option", { name: "Kuvera" });

    await userEvent.selectOptions(filter, "KUVERA");

    await waitFor(() => expect(seen.at(-1)).toBe("?account_id=KUVERA"));
  });
});
