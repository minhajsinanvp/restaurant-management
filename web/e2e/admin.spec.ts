import { expect, test } from "@playwright/test";

import { USERS, login } from "./fixtures";

test("Admin: manager login loads the dashboard", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await login(page, "/admin/login", USERS.manager);
  await expect(page).toHaveURL(/\/admin(\/dashboard)?\/?$/);
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
  // No "something went wrong" / error alert on the landing view.
  await expect(page.getByText(/something went wrong|failed to load/i)).toHaveCount(0);
  expect(errors, `uncaught page errors: ${errors.join(" | ")}`).toEqual([]);
});
