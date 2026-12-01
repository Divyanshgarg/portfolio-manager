import { expect, test } from "@playwright/test";

test.skip(({ isMobile }) => isMobile, "theme and width checks run once, on desktop");

test("the dark theme is applied before the bundle runs, with the dark canvas", async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.setItem("ledger.theme", "dark");
      sessionStorage.setItem("seeded", "1");
    }
  });
  await page.goto("/");

  // On the first DOMContentLoaded the class is already there (theme-init.js).
  const atDomReady = await page.evaluate(
    () =>
      new Promise<boolean>((resolve) => {
        if (document.readyState !== "loading") resolve(document.documentElement.classList.contains("dark"));
        else document.addEventListener("DOMContentLoaded", () => resolve(document.documentElement.classList.contains("dark")));
      }),
  );
  expect(atDomReady).toBe(true);
  await expect(page.locator("html")).toHaveClass(/dark/);
  await expect(page.getByTestId("net-worth")).toBeVisible();
  const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  expect(bg).toBe("rgb(25, 25, 25)");   // --canvas: #191919

  await page.reload();
  await expect(page.locator("html")).toHaveClass(/dark/);
});

for (const width of [900, 1024]) {
  test(`no horizontal overflow at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth);

    await page.goto("/");
    await expect(page.getByTestId("net-worth")).toBeVisible();
    expect(await overflow()).toBeLessThanOrEqual(width);

    await page.goto("/holdings");
    const link = page.locator("main").getByRole("link", { name: "Infosys" });
    await expect(link).toBeVisible();
    expect(await overflow()).toBeLessThanOrEqual(width);

    await link.click();
    await expect(page.getByRole("button", { name: "Back to Holdings" })).toBeVisible();
    expect(await overflow()).toBeLessThanOrEqual(width);
  });
}

test("Back from an instrument returns to Holdings", async ({ page }) => {
  await page.goto("/holdings");
  await page.locator("main").getByRole("link", { name: "Infosys" }).click();
  await page.getByRole("button", { name: "Back to Holdings" }).click();
  await expect(page).toHaveURL(/\/holdings$/);
  await expect(page.locator("main").getByRole("link", { name: "Infosys" })).toBeVisible();
});
