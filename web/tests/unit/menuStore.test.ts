// Counter ↔ ticket share the menu, the top sellers and what the strip knows about an order
// (docs/v2/types/quick-bill.md § Switching screens).
import { createElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { knownOpenOrder, publishLiveFloor, resetLiveFloor } from "@/lib/pos/liveFloor";
import { fetchMenuBundle, getMenuBundle, MENU_FRESH_MS, menuSnapshot, resetMenuStore } from "@/lib/pos/menuStore";
import {
  openingCategory,
  resetTopSellers,
  TOP_SELLERS,
  topSellerItems,
  useTopSellers,
} from "@/lib/pos/topSellers";
import type { MenuItem, Order } from "@/lib/pos/types";

import { flush, mount, type Mounted } from "./renderHelpers";

vi.mock("@/lib/pos/offline/cache", () => ({
  loadCache: vi.fn(async () => ({ menu_items: [], floor: [], kitchen_notes: [{ id: "n1", text: "Less spicy" }], cached_at: null })),
  saveCache: vi.fn(async () => undefined),
}));

let calls: string[] = [];
let topIds = ["m1", "m2", "m3", "m4"];

function item(id: string, category = "Mandhi"): MenuItem {
  return { id, name: `Dish ${id}`, category_name: category, base_price: "100.00", variants: [] } as unknown as MenuItem;
}

const MENU = [item("m1"), item("m2"), item("m3"), item("m4"), item("m5", "Drinks")];

function signIn(slug = "mazak", token = "tok1") {
  localStorage.setItem("meelmate.pos.tenant_slug", slug);
  localStorage.setItem("meelmate.pos.token", token);
  localStorage.setItem("meelmate.pos.user", JSON.stringify({ id: "u1", email: "u@x", role: "cashier" }));
}

function reply(url: string): unknown {
  if (url.includes("/catalog/items/top/")) return topIds.map((id) => ({ menu_item_id: id, quantity: "9" }));
  if (url.includes("/catalog/items/")) return MENU;
  if (url.includes("/catalog/categories/")) {
    return [
      { id: "c2", name: "Drinks", sort_order: 2 },
      { id: "c1", name: "Mandhi", sort_order: 1 },
    ];
  }
  if (url.includes("/tenant/settings/")) return { name: "Mazak", prices_include_tax: true };
  if (url.includes("/catalog/kitchen-notes/")) return { error: "gone" };
  return null;
}

describe("menuStore", () => {
  beforeEach(() => {
    resetMenuStore();
    localStorage.clear();
    calls = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        const path = url.replace(/^.*\/api\/v1/, "");
        calls.push(path);
        if (path.startsWith("/catalog/kitchen-notes/")) {
          return new Response(JSON.stringify({ ok: false, error: { code: "not_found", message: "Not found" } }), {
            status: 404,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response(JSON.stringify({ ok: true, data: reply(path) }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    signIn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    resetMenuStore();
  });

  it("keeps the menu, sorted categories, prefs and the device's notes when the API has none", async () => {
    const bundle = await fetchMenuBundle();
    expect(bundle.items.map((m) => m.id)).toEqual(["m1", "m2", "m3", "m4", "m5"]);
    expect(bundle.categories.map((c) => c.name)).toEqual(["Mandhi", "Drinks"]);
    expect(bundle.prefs).toEqual({ name: "Mazak", prices_include_tax: true });
    expect(bundle.notes).toEqual([{ id: "n1", text: "Less spicy" }]);
    expect(menuSnapshot()).toBe(bundle);
  });

  it("a switch within MENU_FRESH_MS asks nothing; an older menu is asked again", async () => {
    const now = vi.spyOn(Date, "now");
    now.mockReturnValue(1_000_000);
    await getMenuBundle();
    expect(calls).toHaveLength(4);
    now.mockReturnValue(1_000_000 + MENU_FRESH_MS - 1);
    await getMenuBundle();
    expect(calls).toHaveLength(4);
    now.mockReturnValue(1_000_000 + MENU_FRESH_MS + 1);
    await getMenuBundle();
    expect(calls).toHaveLength(8);
  });

  it("two screens asking at once share one round of calls", async () => {
    const [a, b] = await Promise.all([fetchMenuBundle(), fetchMenuBundle()]);
    expect(a).toBe(b);
    expect(calls).toHaveLength(4);
  });

  it("another sign-in never sees the kept menu", async () => {
    await fetchMenuBundle();
    signIn("othershop", "tok2");
    expect(menuSnapshot()).toBeNull();
  });
});

describe("topSellers", () => {
  let mounted: Mounted[] = [];
  let seen: ReturnType<typeof useTopSellers>[] = [];

  function Probe({ menu, enabled }: { menu: MenuItem[]; enabled: boolean }) {
    seen.push(useTopSellers(menu, enabled));
    return createElement("span");
  }

  beforeEach(() => {
    resetMenuStore();
    resetTopSellers();
    localStorage.clear();
    calls = [];
    seen = [];
    topIds = ["m3", "gone", "m1", "m2", "m4"];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        const path = url.replace(/^.*\/api\/v1/, "");
        calls.push(path);
        return new Response(JSON.stringify({ ok: true, data: reply(path) }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    signIn();
  });

  afterEach(() => {
    for (const m of mounted) m.unmount();
    mounted = [];
    resetTopSellers();
    resetMenuStore();
  });

  it("keeps the server's order and drops items no longer on the menu", () => {
    expect(topSellerItems(MENU, ["m3", "gone", "m1"]).map((m) => m.id)).toEqual(["m3", "m1"]);
  });

  it("opens on All until the list is known, then Top sellers on the next screen", async () => {
    expect(openingCategory()).toBe("all");
    await fetchMenuBundle();
    mounted.push(mount(Probe, { menu: MENU, enabled: true }));
    await vi.waitFor(async () => {
      await flush();
      expect(seen.at(-1)?.showTopChip).toBe(true);
    });
    expect(seen.at(-1)?.topItems.map((m) => m.id)).toEqual(["m3", "m1", "m2", "m4"]);
    expect(openingCategory()).toBe(TOP_SELLERS);
    // The next screen starts with the kept list and does not ask again.
    const before = calls.filter((c) => c.includes("/top/")).length;
    mounted.push(mount(Probe, { menu: MENU, enabled: true }));
    await flush();
    expect(seen.at(-1)?.showTopChip).toBe(true);
    expect(calls.filter((c) => c.includes("/top/")).length).toBe(before);
  });

  it("fewer than four top sellers on the menu: no chip, opens on All", async () => {
    topIds = ["m1", "m2", "gone"];
    await fetchMenuBundle();
    mounted.push(mount(Probe, { menu: MENU, enabled: true }));
    await vi.waitFor(async () => {
      await flush();
      expect(calls.some((c) => c.includes("/top/"))).toBe(true);
    });
    await flush();
    expect(seen.at(-1)?.showTopChip).toBe(false);
    expect(openingCategory()).toBe("all");
  });
});

describe("knownOpenOrder", () => {
  beforeEach(() => {
    resetLiveFloor();
    localStorage.clear();
    signIn();
  });

  afterEach(() => resetLiveFloor());

  it("is what the last strip poll saw, for this sign-in only", () => {
    expect(knownOpenOrder("o1")).toBeNull();
    publishLiveFloor({ orders: [{ id: "o1", invoice: "inv1", lines: [] } as unknown as Order] });
    expect(knownOpenOrder("o1")?.invoice).toBe("inv1");
    expect(knownOpenOrder("o2")).toBeNull();
    signIn("othershop", "tok2");
    expect(knownOpenOrder("o1")).toBeNull();
  });
});
