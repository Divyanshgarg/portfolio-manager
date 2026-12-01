import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

const original = window.matchMedia;
function setWidth(px: number) {
  window.matchMedia = ((query: string) => {
    const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1] ?? 0);
    return { matches: px >= min, media: query, addEventListener() {}, removeEventListener() {} };
  }) as unknown as typeof window.matchMedia;
}
beforeEach(() => { localStorage.clear(); setWidth(1400); });
afterEach(() => { window.matchMedia = original; });

const panel = () => screen.findByRole("complementary", { name: "Holdings panel" });

describe("the holdings panel", () => {
  it("marks the open instrument", async () => {
    renderRoute("/instruments/INFY");
    const p = within(await panel());
    const link = await p.findByRole("link", { name: /Infosys/ });
    expect(link).toHaveAttribute("href", "/instruments/INFY");
    expect(link).toHaveAttribute("aria-current", "page");
    expect(p.getByRole("link", { name: /HDFC Bank/ })).not.toHaveAttribute("aria-current");
    expect(p.getByText("Holdings (3)")).toBeInTheDocument();
  });

  it("collapses the panel below 1100px into a slide-over", async () => {
    setWidth(1000);
    renderRoute("/");
    expect(screen.queryByRole("complementary", { name: "Holdings panel" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Holdings" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(await within(dialog).findByRole("link", { name: /Infosys/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

describe("the slide-over", () => {
  it("opens from the top bar, closes on Escape, and opens focused on ⌘K", async () => {
    setWidth(1000);
    renderRoute("/");
    await userEvent.click(screen.getByRole("button", { name: "Holdings" }));
    const dialog = await screen.findByRole("dialog", { name: "Holdings" });
    expect(await within(dialog).findByRole("complementary", { name: "Holdings panel" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    await userEvent.keyboard("{Control>}k{/Control}");
    const again = await screen.findByRole("dialog", { name: "Holdings" });
    expect(within(again).getByRole("combobox", { name: "Search" })).toHaveFocus();
  });

  it("does not open on ⌘K below md", async () => {
    setWidth(600);
    renderRoute("/");
    await userEvent.keyboard("{Meta>}k{/Meta}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("search", () => {
  it("opens a held match on Enter, listing held rows first", async () => {
    const { router } = renderRoute("/");
    const input = await screen.findByRole("combobox", { name: "Search" });
    await userEvent.type(input, "infosys");
    const group = await screen.findByRole("group", { name: "Holdings" });
    expect(within(group).getAllByRole("option")).toHaveLength(1);
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/instruments/INFY"));
  });

  it("search from the dashboard leads to an instrument whose back returns to Dashboard", async () => {
    const { router } = renderRoute("/");
    await userEvent.type(await screen.findByRole("combobox", { name: "Search" }), "infosys");
    await screen.findByRole("group", { name: "Holdings" });
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/instruments/INFY"));

    await userEvent.click(await screen.findByRole("button", { name: "Back to Dashboard" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });

  it("a panel row clicked from another page goes back to that page", async () => {
    const { router } = renderRoute("/transactions");
    const panel = await screen.findByRole("complementary");
    await userEvent.click(await within(panel).findByRole("link", { name: /Infosys/ }));

    await userEvent.click(await screen.findByRole("button", { name: "Back to Transactions" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/transactions"));
  });

  it("a panel row clicked on an instrument page is labelled with that instrument", async () => {
    renderRoute("/instruments/HDFCBANK");
    const panel = await screen.findByRole("complementary");
    await userEvent.click(await within(panel).findByRole("link", { name: /Infosys/ }));

    expect(await screen.findByRole("button", { name: "Back to HDFC Bank" })).toBeInTheDocument();
  });

  it("focuses on ⌘K", async () => {
    renderRoute("/");
    const input = await screen.findByRole("combobox", { name: "Search" });
    expect(input).toHaveAttribute("placeholder", "Search instruments, accounts  ⌘K");
    await userEvent.keyboard("{Meta>}k{/Meta}");
    expect(input).toHaveFocus();
  });

  it("finds a non-held instrument and an account", async () => {
    server.use(http.get(`${API}/instruments`, () => HttpResponse.json([
      ...f.instruments,
      { ...f.instruments[0], id: "TCS", name: "Tata Consultancy", symbol: "TCS" },
      { ...f.instruments[0], id: "NIFTY50", name: "NIFTY 50", symbol: null, exchange: "INDEX" },
    ])));
    renderRoute("/");
    const input = await screen.findByRole("combobox", { name: "Search" });
    await userEvent.type(input, "t");
    const list = await screen.findByRole("listbox");
    await waitFor(() => expect(within(list).getByRole("option", { name: /Tata Consultancy/ })).toBeInTheDocument());
    expect(within(list).getByRole("group", { name: "Indices" })).toBeInTheDocument();
    expect(within(list).getByRole("group", { name: "Instruments" })).toBeInTheDocument();
    expect(within(list).getByRole("option", { name: /NIFTY 50/ })).toBeInTheDocument();
    // held instruments are filtered in the panel, not listed again
    expect(within(list).queryByRole("option", { name: /Infosys/ })).not.toBeInTheDocument();

    await userEvent.clear(input);
    await userEvent.type(input, "zer");
    expect(await screen.findByRole("option", { name: /Zerodha/ })).toBeInTheDocument();
  });

  it("opens the highlighted result on Enter", async () => {
    server.use(http.get(`${API}/instruments`, () => HttpResponse.json([
      ...f.instruments,
      { ...f.instruments[0], id: "TCS", name: "Tata Consultancy", symbol: "TCS" },
    ])));
    const { router } = renderRoute("/");
    const input = await screen.findByRole("combobox", { name: "Search" });
    await userEvent.type(input, "tata");
    await screen.findByRole("option", { name: /Tata Consultancy/ });
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/instruments/TCS"));
    expect(input).toHaveValue("");
  });

  it("clears and blurs on Escape", async () => {
    renderRoute("/");
    const input = await screen.findByRole("combobox", { name: "Search" });
    await userEvent.type(input, "inf");
    await userEvent.keyboard("{Escape}");
    expect(input).toHaveValue("");
    expect(input).not.toHaveFocus();
  });

  it("ignores ⌘K while a form dialog is open", async () => {
    setWidth(1000);
    renderRoute("/transactions");
    await userEvent.click(await screen.findByRole("button", { name: "New transaction" }));
    expect(screen.getAllByRole("dialog")).toHaveLength(1);

    await userEvent.keyboard("{Meta>}k{/Meta}");

    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    expect(screen.getByRole("dialog", { name: "New transaction" })).toBeInTheDocument();
  });

  it("⌘K with only the slide-over open focuses its search", async () => {
    setWidth(1000);
    renderRoute("/");
    await userEvent.click(screen.getByRole("button", { name: "Holdings" }));
    const dialog = await screen.findByRole("dialog");
    (document.activeElement as HTMLElement).blur();

    await userEvent.keyboard("{Meta>}k{/Meta}");

    expect(within(dialog).getByRole("combobox", { name: "Search" })).toHaveFocus();
  });
});
