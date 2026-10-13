import { expect, test } from "@playwright/test";

/** Security headers set by next.config.ts on every route (checked on the POS login page). */
test("security headers on /pos/login", async ({ request }) => {
  const res = await request.get("/pos/login");
  expect(res.status()).toBe(200);
  const h = res.headers();

  const csp = h["content-security-policy"] || "";
  expect(csp).toContain("default-src 'self'");
  expect(csp).toContain("object-src 'none'");
  expect(csp).toContain("frame-ancestors 'none'");
  expect(csp).toContain("base-uri 'self'");

  expect(h["x-frame-options"]).toBe("DENY");
  expect(h["x-content-type-options"]).toBe("nosniff");
  expect(h["referrer-policy"]).toBeTruthy();
  expect(h["permissions-policy"]).toMatch(/camera=\(\)/);
  expect(h["strict-transport-security"]).toMatch(/max-age=\d+/);
  expect(h["x-powered-by"]).toBeUndefined();
});
