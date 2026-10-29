import { expect, test } from "@playwright/test";

import { USERS, login } from "./fixtures";

/**
 * Golden path: POS login → floor → open a free table (or a takeaway) → add an item →
 * send to kitchen → (KDS, in a second browser context, sees the ticket) → one tap on Cash
 * (bill + pay + close, quick-bill.md § Table bill panel) → PAID on the same screen.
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
  // The bill panel's header: "Table T4" over "4 seats · … · ORD-0091".
  const bill = page.locator("#ticket-check");
  const headSub = bill.locator(".tb-head__sub");
  await expect(headSub).toContainText(/ORD-\d+/);
  const orderNumber = ((await headSub.textContent()) || "").match(/ORD-\d+/)![0];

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

  const send = bill.getByRole("button", { name: /send to kitchen/i });
  await expect(send).toBeEnabled();
  await send.click();
  await expect(headSub).toContainText(/in kitchen/i);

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

  // The slip shows the server's total before the bill exists; Cash bills, pays and closes.
  await expect(bill.locator(".qr-totals__grand dd")).toHaveText(/\d/);
  await bill.getByRole("button", { name: /^cash/i }).click();

  // Paid: the table bill stays, stamped PAID with the bill number (no print screen; the
  // server sends the bill to the bill printer). An API error shows with its Ref instead.
  const apiError = main.getByText(/\(Ref: [\w-]+\)/).first();
  const paidStamp = bill.locator(".qr-stamp.is-paid");
  await expect
    .poll(
      async () => {
        if (await paidStamp.isVisible().catch(() => false)) return "paid";
        if (await apiError.isVisible().catch(() => false)) return `API error: ${await apiError.textContent()}`;
        return "waiting";
      },
      { timeout: 20_000, message: "Cash should bill, pay and close on the table" },
    )
    .toBe("paid");
  await expect(page).toHaveURL(/\/pos\/ticket\//);
  await expect(bill.locator(".tb-paid")).toContainText(/bill\s+\S+/i);
  await expect(bill.getByRole("button", { name: /print again/i })).toBeVisible();
});
