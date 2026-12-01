import { act, screen, waitFor, within } from "@testing-library/react";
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

describe("search", () => {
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
    expect(within(list).getByText("Indices")).toBeInTheDocument();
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
    act(() => {});
  });
});
