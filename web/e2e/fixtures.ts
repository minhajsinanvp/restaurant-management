import { expect, type Page } from "@playwright/test";

/**
 * Test-only staff accounts in the `democafe` demo shop, created/reset by
 * e2e/global-setup.ts (never use real accounts here). Override via env.
 */
export const SHOP = process.env.E2E_SHOP || "democafe";
export const PASSWORD = process.env.E2E_PASSWORD || "e2e-smoke-Pass-2026";
export const USERS = {
  manager: process.env.E2E_MANAGER || "e2e_mgr",
  cashier: process.env.E2E_CASHIER || "e2e_cash",
  kitchen: process.env.E2E_KITCHEN || "e2e_kitchen",
} as const;

/** Shared login form used by /pos, /kds and /admin (labels: Shop code / Username / Password). */
export async function login(page: Page, path: string, username: string, password = PASSWORD) {
  await page.goto(path);
  const shop = page.getByLabel(/shop code/i);
  // Hidden on a cafe subdomain; present on localhost.
  if (await shop.isVisible().catch(() => false)) await shop.fill(SHOP);
  await page.getByLabel(/username/i).fill(username);
  await page.getByLabel(/^password$/i).fill(password);
  await page.getByLabel(/^password$/i).press("Enter");
  await expect(page).not.toHaveURL(/\/login/, { timeout: 20_000 });
}
