import { expect, test } from "@playwright/test";

test.skip(({ isMobile }) => isMobile, "the import flow runs once, on desktop");

test("importing a holdings report books its holdings, and undoing removes them", async ({ page }) => {
  const primary = page.getByRole("navigation", { name: "Primary", exact: true });

  await page.goto("/");
  await primary.getByRole("link", { name: "Transactions" }).click();
  await page.locator("main").getByRole("link", { name: "Import", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Import holdings" })).toBeVisible();

  await page.getByLabel("Account").selectOption({ label: "Kite (empty)" });
  await page.getByLabel("Holdings report (.xlsx)").setInputFiles("e2e/fixtures/holdings-sample.xlsx");

  const holdings = page.getByRole("table", { name: "Holdings" });
  await expect(holdings.locator("tbody tr")).toHaveCount(2);
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await expect(page.getByText("Imported 2 holdings")).toBeVisible();

  await primary.getByRole("link", { name: "Holdings" }).click();
  await expect(page.locator("main").getByRole("link", { name: "ZENITHCO" })).toBeVisible();

  await page.goto("/import");
  const past = page.getByRole("table", { name: "Past imports" });
  await past.getByRole("button", { name: "Undo", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Undo import" });
  await dialog.getByRole("button", { name: "Confirm undo" }).click();
  await expect(dialog).toBeHidden();
  await expect(past.getByText("Undone")).toBeVisible();

  await primary.getByRole("link", { name: "Holdings" }).click();
  await expect(page.locator("main").getByRole("link", { name: "Infosys" })).toBeVisible();
  await expect(page.locator("main").getByRole("link", { name: "ZENITHCO" })).toHaveCount(0);
});
