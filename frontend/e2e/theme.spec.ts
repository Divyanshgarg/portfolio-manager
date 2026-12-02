import { expect, test } from "@playwright/test";

test.skip(({ isMobile }) => isMobile, "theme and width checks run once, on desktop");

test("the dark theme is on <html> before the app renders, and the toggle persists a change", async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.setItem("ledger.theme", "dark");
      sessionStorage.setItem("seeded", "1");
    }
    // Record whether `dark` was already on <html> when React first put anything in #root.
    const observer = new MutationObserver(() => {
      const root = document.getElementById("root");
      if (root && root.childElementCount > 0) {
        (window as unknown as { __darkBeforeRender: boolean }).__darkBeforeRender =
          document.documentElement.classList.contains("dark");
        observer.disconnect();
      }
    });
    // The init script can run before <html> exists, so watch the document itself.
    observer.observe(document, { childList: true, subtree: true });
  });
  await page.goto("/");
  await expect(page.getByTestId("net-worth")).toBeVisible();

  const darkBeforeRender = await page.evaluate(
    () => (window as unknown as { __darkBeforeRender?: boolean }).__darkBeforeRender,
  );
  expect(darkBeforeRender).toBe(true);
  await expect(page.locator("html")).toHaveClass(/dark/);
  expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe("rgb(25, 25, 25)");   // --canvas: #191919

  // dark -> system -> light, then the choice survives a reload.
  await page.getByRole("button", { name: "Theme: Dark" }).click();
  await page.getByRole("button", { name: "Theme: System" }).click();
  await expect(page.getByRole("button", { name: "Theme: Light" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Theme: Light" })).toBeVisible();
  await expect(page.locator("html")).not.toHaveClass(/dark/);
  expect(await page.evaluate(() => localStorage.getItem("ledger.theme"))).toBe("light");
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
    await expect(page.locator("main .recharts-surface").first()).toBeVisible();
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

test("the root font size is 16px and the desktop top bar is 48px tall", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("net-worth")).toBeVisible();
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).fontSize)).toBe("16px");
  const bar = await page.locator("header").first().boundingBox();
  expect(bar!.height).toBe(48);
  expect(await page.evaluate(() => getComputedStyle(document.body).fontSize)).toBe("13px");
});
