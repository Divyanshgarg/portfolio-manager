import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

describe("Accounts & instruments", () => {
  it("an instrument opened from Setup goes back to Setup", async () => {
    const { router } = renderRoute("/setup");
    const instruments = await screen.findByRole("table", { name: "Instruments" });
    await userEvent.click(within(instruments).getByRole("link", { name: "Infosys" }));

    await userEvent.click(await screen.findByRole("button", { name: "Back to Setup" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/setup"));
  });

  it("lists both", async () => {
    renderRoute("/setup");

    // Name and institution are both "Kuvera" in the fixture, so match the whole row.
    const accounts = await screen.findByRole("table", { name: "Accounts" });
    expect(within(accounts).getByRole("row", { name: "Kuvera Kuvera DEMAT Active" })).toBeInTheDocument();
    const instruments = await screen.findByRole("table", { name: "Instruments" });
    expect(within(instruments).getByRole("link", { name: "Infosys" })).toHaveAttribute("href", "/instruments/INFY");
  });

  it("stacks accounts and instruments on a phone", async () => {
    renderRoute("/setup");

    const accounts = await screen.findByRole("list", { name: "Accounts (phone)" });
    expect(within(accounts).getAllByRole("listitem")[1]).toHaveTextContent("Kuvera · DEMAT · Active");
    const instruments = await screen.findByRole("list", { name: "Instruments (phone)" });
    expect(within(instruments).getByRole("link", { name: "Infosys" })).toHaveAttribute("href", "/instruments/INFY");
    expect(within(instruments).getAllByRole("listitem")[1]).toHaveTextContent("INE009A01021");
  });

  it("adds an account", async () => {
    const bodies: unknown[] = [];
    server.use(http.post(`${API}/accounts`, async ({ request }) => {
      bodies.push(await request.json());
      return HttpResponse.json(f.accounts[0], { status: 201 });
    }));
    renderRoute("/setup");

    await userEvent.click(await screen.findByRole("button", { name: "Add account" }));
    const dialog = screen.getByRole("dialog", { name: "Add account" });
    await userEvent.type(within(dialog).getByLabelText("ID"), "GROWW");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Groww");
    await userEvent.type(within(dialog).getByLabelText("Institution"), "Groww");
    await userEvent.selectOptions(within(dialog).getByLabelText("Type"), "DEMAT");
    await userEvent.type(within(dialog).getByLabelText("Opened on"), "2026-04-01");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(bodies).toEqual([
      { id: "GROWW", name: "Groww", institution: "Groww", account_type: "DEMAT", opened_on: "2026-04-01" },
    ]));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("requires an institution for an account", async () => {
    const bodies: unknown[] = [];
    server.use(http.post(`${API}/accounts`, async ({ request }) => {
      bodies.push(await request.json());
      return HttpResponse.json(f.accounts[0], { status: 201 });
    }));
    renderRoute("/setup");
    await userEvent.click(await screen.findByRole("button", { name: "Add account" }));
    const dialog = screen.getByRole("dialog", { name: "Add account" });
    await userEvent.type(within(dialog).getByLabelText("ID"), "GROWW");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Groww");

    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(within(dialog).getByLabelText("Institution")).toHaveAccessibleDescription("Required");
    expect(bodies).toEqual([]);
  });

  it("adds an index instrument with empty fields sent as null", async () => {
    const bodies: unknown[] = [];
    server.use(http.post(`${API}/instruments`, async ({ request }) => {
      bodies.push(await request.json());
      return HttpResponse.json(f.instruments[0], { status: 201 });
    }));
    renderRoute("/setup");

    await userEvent.click(await screen.findByRole("button", { name: "Add instrument" }));
    const dialog = screen.getByRole("dialog", { name: "Add instrument" });
    await userEvent.type(within(dialog).getByLabelText("ID"), "NIFTY50");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Nifty 50");
    await userEvent.selectOptions(within(dialog).getByLabelText("Asset class"), "EQUITY");
    await userEvent.selectOptions(within(dialog).getByLabelText("Exchange"), "INDEX");
    await userEvent.type(within(dialog).getByLabelText("Symbol"), "Nifty 50");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(bodies).toEqual([{
      id: "NIFTY50", name: "Nifty 50", asset_class: "EQUITY", valuation_method: "MARKET_PRICE",
      isin: null, symbol: "Nifty 50", exchange: "INDEX", amfi_scheme_code: null,
    }]));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows a duplicate rejection inline", async () => {
    // The backend's real wording (routers/accounts.py).
    server.use(http.post(`${API}/accounts`, () =>
      HttpResponse.json({ detail: "account 'ZERODHA' exists" }, { status: 409 })));
    renderRoute("/setup");

    await userEvent.click(await screen.findByRole("button", { name: "Add account" }));
    const dialog = screen.getByRole("dialog", { name: "Add account" });
    await userEvent.type(within(dialog).getByLabelText("ID"), "ZERODHA");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Zerodha");
    await userEvent.type(within(dialog).getByLabelText("Institution"), "Zerodha");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("exists");
  });

  it("requires the identifying fields", async () => {
    renderRoute("/setup");
    await userEvent.click(await screen.findByRole("button", { name: "Add instrument" }));
    const dialog = screen.getByRole("dialog", { name: "Add instrument" });

    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(within(dialog).getByLabelText("ID")).toHaveAccessibleDescription("Required");
    expect(within(dialog).getByLabelText("Name")).toHaveAccessibleDescription("Required");
  });
});
