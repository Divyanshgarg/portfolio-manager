// Screenshot every route for a UI pass, at desktop (1440x900, light and dark) and Pixel 7.
//
//   # with the e2e stack up (never the dev database):
//   .venv/bin/python scripts/e2e_db.py serve 8001
//   cd frontend && VITE_API_TARGET=http://127.0.0.1:8001 npx vite --port 5174
//   node scripts/ui_pass_screenshots.mjs before docs/ui-pass/2026-11-28
//
// Writes <prefix>-<route>-<desktop|desktop-dark|phone>.png, plus <prefix>-touch-targets.txt:
// every visible control on the phone under 44px tall or wide. In the full-page phone shots
// the fixed bottom tab bar is drawn at the end of the page, so it does not cover content
// (except under an open dialog). Uses the chromium frontend/'s @playwright/test installed.
import { createRequire } from "node:module";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

const require = createRequire(new URL("../frontend/package.json", import.meta.url));
const { chromium, devices } = require("@playwright/test");

const [prefix = "before", outDir = "docs/ui-pass/2026-11-28", base = "http://127.0.0.1:5174"] = process.argv.slice(2);
mkdirSync(outDir, { recursive: true });

const ROUTES = [
  { name: "dashboard", path: "/" },
  {
    name: "holdings", path: "/holdings",
    // Expand the lots of the first holding, in whichever layout is showing.
    prepare: (page) => page.getByRole("button", { name: /^Show lots for / }).filter({ visible: true }).first().click(),
    ready: (page) => page.getByRole("table", { name: "Open lots" }).filter({ visible: true }).first().waitFor(),
  },
  { name: "instrument", path: "/instruments/INFY" },
  { name: "ledger", path: "/transactions" },
  {
    name: "transactions", path: "/transactions",
    prepare: (page) => page.getByRole("button", { name: "New transaction" }).click(),
    ready: (page) => page.getByRole("dialog", { name: "New transaction" }).waitFor(),
  },
  { name: "setup", path: "/setup" },
  { name: "404", path: "/no-such-page" },
];

const SIZES = [
  { name: "desktop", options: { viewport: { width: 1440, height: 900 } } },
  { name: "desktop-dark", options: { viewport: { width: 1440, height: 900 }, colorScheme: "dark" } },
  { name: "phone", options: { ...devices["Pixel 7"] } },
];

const smallTargets = (page) => page.evaluate(() =>
  [...document.querySelectorAll("a[href],button,select,input")]
    .filter((el) => el.offsetParent !== null || getComputedStyle(el).position === "fixed")
    .map((el) => ({ el, r: el.getBoundingClientRect() }))
    .filter(({ r }) => r.width > 0 && (r.height < 44 || r.width < 44))
    .map(({ el, r }) => `${Math.round(r.width)}x${Math.round(r.height)}  <${el.tagName.toLowerCase()}> ${
      (el.getAttribute("aria-label") || el.textContent || el.getAttribute("name") || "").trim().slice(0, 40)}`));

const small = [];
const browser = await chromium.launch();
try {
  for (const size of SIZES) {
    const context = await browser.newContext(size.options);
    const page = await context.newPage();
    for (const route of ROUTES) {
      await page.goto(base + route.path);
      await page.waitForLoadState("networkidle");
      if (route.prepare) await route.prepare(page);
      if (route.ready) await route.ready(page);
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(300);   // let charts finish their first paint
      if (size.name === "phone") small.push(...(await smallTargets(page)).map((t) => `${route.path}  ${t}`));
      const unpin = size.name === "phone" && route.name !== "transactions"
        ? await page.addStyleTag({ content: 'nav[aria-label="Primary (mobile)"]{position:static!important}' })
        : null;
      const file = path.join(outDir, `${prefix}-${route.name}-${size.name}.png`);
      await page.screenshot({ path: file, fullPage: true });
      console.log(file);
      if (unpin) await unpin.evaluate((el) => el.remove());
    }
    await context.close();
  }
} finally {
  await browser.close();
}
writeFileSync(path.join(outDir, `${prefix}-touch-targets.txt`), small.join("\n") + "\n");
