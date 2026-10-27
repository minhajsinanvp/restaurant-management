import { expect, test } from "@playwright/test";

import { USERS, login } from "./fixtures";

/**
 * Golden path: POS login → floor → open a free table (or a takeaway) → add an item →
 * send to kitchen → (KDS, in a second browser context, sees the ticket) → bill →
 * pay cash → receipt.
 * The KDS check happens before payment: a closed order drops off the KDS board.
 */
test("POS order → KDS ticket → bill → cash → receipt", async ({ page, browser }) => {
  await login(page, "/pos/login", USERS.cashier);
  await expect(page).toHaveURL(/\/pos\/floor/);
  await expect(page.getByRole("heading", { name: /floor/i })).toBeVisible();

  // The tables arrive after the heading: wait for them before choosing.
  await page
    .getByRole("button", { name: /seats? (free|occupied|reserved|blocked|pending)$/i })
    .first()
    .waitFor({ timeout: 15_000 })
    .catch(() => {});
  // Prefer a free dine-in table; fall back to a takeaway so a busy demo floor can't block us.
  const freeTable = page.getByRole("button", { name: /seats? free$/i }).first();
  if (await freeTable.isVisible().catch(() => false)) {
    await freeTable.click();
  } else {
    await page.getByRole("button", { name: /new takeaway/i }).click();
  }
  await expect(page).toHaveURL(/\/pos\/ticket\//, { timeout: 20_000 });

  const main = page.getByRole("main");
  const heading = main.getByRole("heading", { name: /^ORD-\d+/ });
  await expect(heading).toBeVisible();
  const orderNumber = ((await heading.textContent()) || "").trim();

  // Single-size menu item (no size picker, no modifier groups — a required group would keep
  // Add disabled), e.g. "Tender coconut ₹50 · One" (whole prices drop ".00" on the tiles).
  const item = main
    .getByRole("button", { name: /\d(?:\.\d{2})? · / })
    .filter({ hasNotText: /options/i })
    .first();
  await item.click();
  const addDialog = page.getByRole("dialog");
  if (await addDialog.isVisible().catch(() => false)) {
    await addDialog.getByRole("button", { name: /^add/i }).click();
  }

  const send = page.getByRole("button", { name: /send kitchen|fire new/i }).first();
  await expect(send).toBeEnabled();
  await send.click();
  await expect(main.getByText(/status: in_kitchen|in kitchen/i)).toBeVisible();

  await test.step("KDS: kitchen login sees the ticket", async () => {
    const kdsContext = await browser.newContext();
    const kds = await kdsContext.newPage();
    try {
      await login(kds, "/kds/login", USERS.kitchen);
      await expect(kds).toHaveURL(/\/kds/);
      await expect(kds.getByRole("article").filter({ hasText: orderNumber })).toBeVisible({
        timeout: 20_000,
      });
    } finally {
      await kdsContext.close();
    }
  });

  const billAll = page.getByRole("button", { name: /bill all/i });
  if (await billAll.isVisible().catch(() => false)) {
    await billAll.click();
  } else {
    await page.getByRole("button", { name: /^bill/i }).and(page.locator(":enabled")).first().click();
  }
  await expect(main.getByText(/grand total|net total/i).first()).toBeVisible();

  await page.getByRole("group", { name: /payment method/i }).getByRole("button", { name: /cash/i }).click();
  await page.getByRole("button", { name: /pay due/i }).click();

  // Either we land on the receipt, or the ticket shows an API error (surface it with its Ref).
  const apiError = main.getByText(/\(Ref: [\w-]+\)/).first();
  await expect
    .poll(
      async () => {
        if (/\/pos\/receipt\//.test(page.url())) return "receipt";
        if (await apiError.isVisible().catch(() => false)) return `API error: ${await apiError.textContent()}`;
        return "waiting";
      },
      { timeout: 20_000, message: "pay + close should open the receipt" },
    )
    .toBe("receipt");
  await expect(page.getByText(/bill\s+\S+/i).first()).toBeVisible();
  await expect(page.getByRole("button", { name: /print/i })).toBeVisible();
});
