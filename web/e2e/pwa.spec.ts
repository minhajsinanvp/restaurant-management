import { expect, test } from "@playwright/test";

/**
 * PWA smoke (docs/v2/types/pwa.md): the service worker installs from the POS, an offline
 * reload still renders the POS shell, unknown screens get the offline page, and API
 * calls are never cached. Needs a PRODUCTION build (the worker is not registered in dev).
 */
test("POS shell works offline after the service worker installs", async ({ page, context }) => {
  await page.goto("/pos/login");
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.waitForFunction(() => !!navigator.serviceWorker.controller, null, { timeout: 15_000 });

  const manifest = await page.request.get("/manifest.webmanifest");
  expect(manifest.ok()).toBe(true);
  expect(await manifest.json()).toMatchObject({ start_url: "/pos", display: "standalone" });

  // Give install-time warming a moment, then go offline.
  await expect
    .poll(async () =>
      page.evaluate(async () => {
        const name = (await caches.keys()).find((n) => n.startsWith("mm-pages-"));
        return name ? (await (await caches.open(name)).keys()).length : 0;
      }),
    )
    .toBeGreaterThan(3);

  await context.setOffline(true);
  await page.reload();
  await expect(page.getByLabel(/^password$/i)).toBeVisible();

  await page.goto("/pos/ticket/00000000-0000-4000-8000-000000000000");
  await expect(page.getByRole("heading", { name: "You're offline" })).toBeVisible();
  await context.setOffline(false);

  const cached = await page.evaluate(async () => {
    const urls: string[] = [];
    for (const name of await caches.keys()) {
      for (const req of await (await caches.open(name)).keys()) urls.push(req.url);
    }
    return urls;
  });
  expect(cached.filter((u) => u.includes("/api/"))).toEqual([]);
});
