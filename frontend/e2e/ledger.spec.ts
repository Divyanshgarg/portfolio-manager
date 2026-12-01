import { expect, test } from "@playwright/test";

test.skip(({ isMobile }) => isMobile, "the booking flow runs once, on desktop");

test("a buy shows in holdings and net worth, and reversing it removes it", async ({ page }) => {
  const primary = page.getByRole("navigation", { name: "Primary", exact: true });

  await page.goto("/");
  await expect(page.getByTestId("net-worth")).toHaveText("₹10,205.00");

  await primary.getByRole("link", { name: "Accounts" }).click();
  const accounts = page.getByRole("table", { name: "Accounts" });
  await accounts.getByRole("link").first().click();
  await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toBeVisible();
  await page.getByRole("button", { name: "Back to Accounts" }).click();
  await expect(accounts).toBeVisible();

  await primary.getByRole("link", { name: "Transactions" }).click();
  await page.getByRole("button", { name: "New transaction" }).click();
  const dialog = page.getByRole("dialog", { name: "New transaction" });
  await dialog.getByLabel("Type").selectOption("BUY");
  await dialog.getByLabel("Account").selectOption("ZERODHA");
  await dialog.getByLabel("Instrument").selectOption("TCS");
  await dialog.getByLabel("Trade date").fill("2026-09-15");
  await dialog.getByLabel("Quantity").fill("5");
  await dialog.getByLabel("Price").fill("3000");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toBeHidden();

  await primary.getByRole("link", { name: "Holdings" }).click();
  await expect(page.locator("main").getByRole("link", { name: "Tata Consultancy Services" })).toBeVisible();

  await primary.getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByTestId("net-worth")).toHaveText("₹25,455.00");   // + 5 x 3050.00

  await primary.getByRole("link", { name: "Transactions" }).click();
  const ledger = page.getByRole("table", { name: "Ledger" });
  await ledger.getByRole("row", { name: /Tata Consultancy Services/ })
    .getByRole("button", { name: "Reverse" }).click();
  const reverse = page.getByRole("dialog", { name: "Reverse transaction" });
  await reverse.getByLabel("Reason").fill("e2e test");
  await reverse.getByRole("button", { name: "Confirm reversal" }).click();
  await expect(reverse).toBeHidden();

  await primary.getByRole("link", { name: "Holdings" }).click();
  await expect(page.locator("main").getByRole("link", { name: "Infosys" })).toBeVisible();
  await expect(page.locator("main").getByRole("link", { name: "Tata Consultancy Services" })).toHaveCount(0);

  await primary.getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByTestId("net-worth")).toHaveText("₹10,205.00");
});
