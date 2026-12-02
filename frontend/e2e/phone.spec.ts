import { expect, test } from "@playwright/test";

test.skip(({ isMobile }) => !isMobile, "phone layout only");

test("the phone layout uses a bottom tab bar and stacked holdings", async ({ page }) => {
  await page.goto("/holdings");

  await expect(page.getByRole("navigation", { name: "Primary (mobile)" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary", exact: true })).toBeHidden();
  await expect(page.getByRole("list", { name: "Equity holdings (phone)" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Equity holdings" })).toBeHidden();

  await page.getByRole("navigation", { name: "Primary (mobile)" }).getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByTestId("net-worth")).toBeVisible();
});

test("phone bottom-bar tabs are at least 44px tall (rem utilities are not shrunk)", async ({ page }) => {
  await page.goto("/holdings");
  const tab = page.getByRole("navigation", { name: "Primary (mobile)" }).getByRole("link", { name: "Dashboard" });
  const box = await tab.boundingBox();
  expect(box!.height).toBeGreaterThanOrEqual(44);
});
