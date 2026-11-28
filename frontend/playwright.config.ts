import { defineConfig, devices } from "@playwright/test";

// A separate API (8001) on the ledger_e2e database and a separate Vite (5174),
// so a running `make dev` is never touched.
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  reporter: [["list"], ["html", { open: "never" }]],
  fullyParallel: false,
  use: { baseURL: "http://127.0.0.1:5174", trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [
    {
      command: "../.venv/bin/python ../scripts/e2e_db.py serve 8001",
      url: "http://127.0.0.1:8001/health",
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: "npx vite --port 5174",
      url: "http://127.0.0.1:5174",
      env: { VITE_API_TARGET: "http://127.0.0.1:8001" },
      reuseExistingServer: false,
    },
  ],
});
