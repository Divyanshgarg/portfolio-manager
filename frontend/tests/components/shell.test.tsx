import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderRoute } from "../render";

describe("the app shell", () => {
  it("has a desktop and a phone navigation with the same four links", () => {
    renderRoute("/");

    for (const name of ["Primary", "Primary (mobile)"]) {
      const nav = screen.getByRole("navigation", { name });
      expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual(
        ["Dashboard", "Holdings", "Transactions", "Setup"]);
    }
  });

  it("gives each phone tab a 44px-tall touch target", () => {
    renderRoute("/");

    const tabs = within(screen.getByRole("navigation", { name: "Primary (mobile)" })).getAllByRole("link");
    for (const tab of tabs) expect(tab).toHaveClass("py-3.5", "text-xs");   // 14 + 16 + 14 = 44px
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

    expect(await screen.findByRole("link", { name: "Back to the dashboard" })).toHaveClass("dark:text-sky-400");
  });
});
