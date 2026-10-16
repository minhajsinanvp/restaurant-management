import { describe, expect, it } from "vitest";

import manifest from "@/app/manifest";
import { surfaceFromPath, surfaceHome } from "@/components/system/surfaceHome";
import { isShellPath, serviceWorkerUrl, swMode, warmableResourceUrls } from "@/lib/pwa/config";

describe("swMode", () => {
  it("registers only in production builds", () => {
    expect(swMode("production", undefined)).toBe("register");
    expect(swMode("development", undefined)).toBe("off");
    expect(swMode("test", undefined)).toBe("off");
  });
  it("kill switch unregisters", () => {
    expect(swMode("production", "1")).toBe("unregister");
    expect(swMode("production", "true")).toBe("unregister");
  });
});

describe("serviceWorkerUrl", () => {
  it("versions the worker by build id", () => {
    expect(serviceWorkerUrl("b123")).toBe("/sw.js?v=b123");
    expect(serviceWorkerUrl("a b")).toBe("/sw.js?v=a%20b");
  });
});

describe("isShellPath", () => {
  it("covers POS and KDS only", () => {
    for (const p of ["/pos", "/pos/floor", "/pos/ticket/1", "/kds", "/kds/board"]) {
      expect(isShellPath(p)).toBe(true);
    }
    for (const p of ["/", "/admin", "/posx", "/kdsboard", "/superadmin"]) {
      expect(isShellPath(p)).toBe(false);
    }
  });
});

describe("warmableResourceUrls", () => {
  it("keeps same-origin static chunks and local brand images, nothing else", () => {
    const origin = "https://cafe.meelmate.in";
    const urls = warmableResourceUrls(
      [
        `${origin}/_next/static/chunks/main.js`,
        `${origin}/_next/static/chunks/main.js`,
        `${origin}/_next/image?url=%2Fbrand%2Fmeelmate-logo.png&w=96&q=75`,
        `${origin}/_next/image?url=https%3A%2F%2Fapi.meelmate.in%2Fmedia%2Fx.png&w=96&q=75`,
        `${origin}/api/v1/orders/`,
        "https://api.meelmate.in/api/v1/catalog/items/",
        `${origin}/brand/meelmate-logo.png`,
        "not a url ::",
      ],
      origin,
    );
    expect(urls).toEqual([
      "/_next/static/chunks/main.js",
      "/_next/image?url=%2Fbrand%2Fmeelmate-logo.png&w=96&q=75",
      "/brand/meelmate-logo.png",
    ]);
  });
});

describe("manifest", () => {
  it("is an installable standalone POS app", () => {
    const m = manifest();
    expect(m.name).toBe("MeelMate POS");
    expect(m.start_url).toBe("/pos");
    expect(m.display).toBe("standalone");
    const purposes = (m.icons || []).map((i) => `${i.sizes}:${i.purpose}`);
    expect(purposes).toEqual(
      expect.arrayContaining(["192x192:any", "512x512:any", "192x192:maskable", "512x512:maskable"]),
    );
  });
});

describe("surfaceHome", () => {
  it("maps a URL to the right 'back to' link", () => {
    expect(surfaceHome(surfaceFromPath("/pos/ticket/abc")).href).toBe("/pos/floor");
    expect(surfaceHome(surfaceFromPath("/kds/nope")).href).toBe("/kds/board");
    expect(surfaceHome(surfaceFromPath("/admin/x")).href).toBe("/admin/dashboard");
    expect(surfaceHome(surfaceFromPath("/superadmin/shops/1")).href).toBe("/superadmin");
    expect(surfaceHome(surfaceFromPath("/random")).href).toBe("/");
    expect(surfaceFromPath(null)).toBe("hub");
  });
});
