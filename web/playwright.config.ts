import { defineConfig, devices } from "@playwright/test";

/**
 * E2E smoke against the running Docker stack (docker compose up -d).
 *   npm run e2e                      # all smoke tests
 *   E2E_WEB_URL=... E2E_API_URL=...  # point elsewhere
 *   E2E_SKIP_SEED=1                  # don't touch the dev DB (users must already exist)
 *
 * Use localhost (not 127.0.0.1) for the API: another project may bind 127.0.0.1:8000.
 */
export const WEB_URL = process.env.E2E_WEB_URL || "http://localhost:3000";
export const API_URL = process.env.E2E_API_URL || "http://localhost:8000";

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  fullyParallel: false,
  workers: 1, // shared dev DB + per-IP login throttle (10/min)
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : [["list"]],
  use: {
    baseURL: WEB_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    actionTimeout: 15_000,
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1366, height: 900 } } }],
});
