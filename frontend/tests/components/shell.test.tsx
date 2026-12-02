import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { http, HttpResponse } from "msw";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

const phoneNav = () => within(screen.getByRole("navigation", { name: "Primary (mobile)" }));

describe("the app shell", () => {
  it("has a desktop and a phone navigation with their links", () => {
    renderRoute("/");

    const desktop = screen.getByRole("navigation", { name: "Primary" });
    expect(within(desktop).getAllByRole("link").map((a) => a.textContent)).toEqual(
      ["Dashboard", "Holdings", "Accounts", "Transactions", "Import", "Setup"]);
    const phone = screen.getByRole("navigation", { name: "Primary (mobile)" });
    expect(within(phone).getAllByRole("link").map((a) => a.textContent)).toEqual(
      ["Dashboard", "Holdings", "Accounts", "Transactions"]);
    expect(within(phone).getByRole("button", { name: "More" })).toBeInTheDocument();
  });

  it("gives each phone tab a 44px-tall touch target", () => {
    renderRoute("/");

    const phone = within(screen.getByRole("navigation", { name: "Primary (mobile)" }));
    for (const tab of [...phone.getAllByRole("link"), phone.getByRole("button", { name: "More" })]) {
      expect(tab).toHaveClass("py-3.5", "text-xs");   // 14 + 16 + 14 = 44px
    }
  });

  it("opens the More menu with Import, Setup and Theme, and closes it on Escape", async () => {
    renderRoute("/");
    const phone = within(screen.getByRole("navigation", { name: "Primary (mobile)" }));
    const more = phone.getByRole("button", { name: "More" });
    expect(more).toHaveAttribute("aria-expanded", "false");

    await userEvent.click(more);

    expect(more).toHaveAttribute("aria-expanded", "true");
    const menu = within(document.getElementById(more.getAttribute("aria-controls")!)!);
    expect(menu.getByRole("link", { name: "Import" })).toHaveAttribute("href", "/import");
    expect(menu.getByRole("link", { name: "Setup" })).toHaveAttribute("href", "/setup");
    expect(menu.getByRole("button", { name: /^Theme:/ })).toBeInTheDocument();

    await userEvent.keyboard("{Escape}");

    expect(phoneNav().queryByRole("link", { name: "Import" })).not.toBeInTheDocument();
    expect(more).toHaveAttribute("aria-expanded", "false");
    expect(more).toHaveFocus();
  });

  it("closes the More menu when a link in it is followed", async () => {
    renderRoute("/");
    const phone = within(screen.getByRole("navigation", { name: "Primary (mobile)" }));

    await userEvent.click(phone.getByRole("button", { name: "More" }));
    await userEvent.click(phoneNav().getByRole("link", { name: "Setup" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Accounts & instruments" })).toBeInTheDocument();
    expect(phoneNav().queryByRole("link", { name: "Import" })).not.toBeInTheDocument();
  });

  it("closes the More popover when a link to the current page is tapped", async () => {
    renderRoute("/setup");
    const phone = within(screen.getByRole("navigation", { name: "Primary (mobile)" }));

    await userEvent.click(phone.getByRole("button", { name: "More" }));
    await userEvent.click(phoneNav().getByRole("link", { name: "Setup" }));

    expect(phoneNav().queryByRole("link", { name: "Import" })).not.toBeInTheDocument();
  });

  it("closes the More popover when focus leaves it", async () => {
    renderRoute("/");
    const phone = within(screen.getByRole("navigation", { name: "Primary (mobile)" }));
    await userEvent.click(phone.getByRole("button", { name: "More" }));
    phoneNav().getByRole("link", { name: "Import" }).focus();

    await userEvent.tab({ shift: true }); await userEvent.tab({ shift: true });

    expect(phoneNav().queryByRole("link", { name: "Import" })).not.toBeInTheDocument();
  });

  it("shows the NIFTY 50 ticker with its change", async () => {
    renderRoute("/");

    const link = await screen.findByRole("link", { name: /NIFTY 50/ });
    expect(link).toHaveAttribute("href", "/instruments/NIFTY50");
    expect(link).toHaveTextContent("24,120.50");
    expect(link).toHaveTextContent("+0.50%");
    expect(link).not.toHaveTextContent("₹");
  });

  it("shows a dash in the ticker without prices", async () => {
    server.use(http.get(`${API}/market/ticker`, () => HttpResponse.json([
      { instrument_id: "NIFTY50", name: "NIFTY 50", close: null, prev_close: null,
        price_date: null, change: null, change_pct: null }])));
    renderRoute("/");

    const link = await screen.findByRole("link", { name: /NIFTY 50/ });
    expect(link).toHaveTextContent("—");
  });

  it("makes Import reachable from the top bar", async () => {
    renderRoute("/");

    await userEvent.click(within(screen.getByRole("navigation", { name: "Primary" }))
      .getByRole("link", { name: "Import" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Import holdings" })).toBeInTheDocument();
  });

  it("has Accounts pages", async () => {
    renderRoute("/accounts/ZERODHA");

    expect(await screen.findByRole("heading", { level: 1, name: "Account" })).toBeInTheDocument();
  });

  it("navigates between screens", async () => {
    renderRoute("/");
    const nav = screen.getByRole("navigation", { name: "Primary" });

    await userEvent.click(within(nav).getByRole("link", { name: "Holdings" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Holdings" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Holdings" })).toHaveAttribute("aria-current", "page");
  });

  it("marks only the current screen, so Dashboard is not active at /holdings", () => {
    renderRoute("/holdings");
    const nav = screen.getByRole("navigation", { name: "Primary" });

    expect(within(nav).getByRole("link", { name: "Holdings" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Dashboard" })).not.toHaveAttribute("aria-current");
  });

  it("shows a not-found page for an unknown path", async () => {
    renderRoute("/nowhere");

    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });

  it("keeps the not-found link readable in dark mode", async () => {
    renderRoute("/nowhere");

    expect(await screen.findByRole("link", { name: "Back to the dashboard" })).toHaveClass("text-accent");
  });
});

describe("the top bar in the desktop app", () => {
  const w = window as unknown as Record<string, unknown>;
  afterEach(() => { delete w.__TAURI_INTERNALS__; });

  it("doubles as the window's title bar: it drags the window and leaves room for the traffic lights", () => {
    w.__TAURI_INTERNALS__ = {};
    renderRoute("/");

    const bar = screen.getByRole("banner");
    expect(bar).toHaveAttribute("data-tauri-drag-region");
    expect(bar).toHaveClass("pl-[84px]");
  });

  it("is a plain bar in a browser", () => {
    renderRoute("/");

    const bar = screen.getByRole("banner");
    expect(bar).not.toHaveAttribute("data-tauri-drag-region");
    expect(bar).not.toHaveClass("pl-[84px]");
  });
});
