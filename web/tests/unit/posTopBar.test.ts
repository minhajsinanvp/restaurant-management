// The one POS top bar (docs/v2/types/quick-bill.md § Top bar).
import { createElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { LiveFloor } from "@/lib/pos/liveFloor";
import type { Order } from "@/lib/pos/types";

let pathname = "/pos/counter";
vi.mock("next/navigation", () => ({
  usePathname: () => pathname,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
}));
vi.mock("next/image", () => ({ default: (props: { alt: string; src: string }) => createElement("img", { alt: props.alt }) }));
vi.mock("@/components/pos/PrinterStatusPill", () => ({ PrinterStatusPill: () => null }));
vi.mock("@/components/pos/StaffMenu", () => ({
  StaffMenu: ({ name }: { name: string }) => createElement("button", { className: "staff-menu__btn" }, name),
}));
let live: LiveFloor | null = null;
vi.mock("@/lib/pos/liveFloor", () => ({ useLiveFloor: () => live }));
let frame: { shopName: string | null; waitersCanBill: boolean } | null = null;
vi.mock("@/lib/pos/posFrame", () => ({ usePosFrame: () => frame }));
/** The shop's switches (shared features store); null = not known yet. */
let features: string[] | null = null;
vi.mock("@/lib/pos/usePosFeatures", async () => {
  const { shopFeaturesFrom } = await import("@/lib/shopFeatures");
  return {
    usePosFeatures: () =>
      shopFeaturesFrom(features == null ? null : { features, fresh: true, failed: false, at: 1 }),
  };
});
let role = "cashier";
vi.mock("@/lib/pos/usePosSession", () => ({
  usePosSession: () => ({ ready: true, token: "t", slug: "democafe", user: { id: "u1", email: "u@x", username: "anu", role } }),
}));

import { PosTopBar, posSectionFor } from "@/components/pos/PosTopBar";

import { mount, type Mounted } from "./renderHelpers";

const NOW = Date.parse("2026-10-28T10:40:00Z");

function order(id: string, createdAt: string): Order {
  return {
    id,
    number: `ORD-${id}`,
    status: "open",
    table: null,
    table_label: "Takeaway",
    invoice: null,
    // One dish: an order with no items is not an open order (quick-bill.md § Leaving an empty bill).
    lines: [{ id: `${id}a`, name_snapshot: "Tea", quantity: "1", unit_price: "15.00", status: "pending", invoice: null }],
    created_at: createdAt,
  };
}

describe("posSectionFor", () => {
  it("maps each POS path to its tab; a ticket is Billing for roles that bill", () => {
    expect(posSectionFor("/pos/counter", true)).toBe("billing");
    expect(posSectionFor("/pos/ticket/abc", true)).toBe("billing");
    expect(posSectionFor("/pos/ticket/abc", false)).toBe("floor");
    expect(posSectionFor("/pos/floor", true)).toBe("billing");
    expect(posSectionFor("/pos/floor", false)).toBe("floor");
    expect(posSectionFor("/pos/open", true)).toBe("open");
    expect(posSectionFor("/pos/bills", true)).toBe("bills");
    expect(posSectionFor("/pos/day", true)).toBe("day");
    expect(posSectionFor("/pos/account", true)).toBe("account");
    expect(posSectionFor("/pos/receipt/x", true)).toBeNull();
  });
});

describe("PosTopBar", () => {
  let mounted: Mounted | null = null;

  beforeEach(() => {
    pathname = "/pos/counter";
    role = "cashier";
    frame = { shopName: "Big Day Cafe", waitersCanBill: true };
    features = ["billing.pos", "tables.floor", "billing.bills", "billing.day_close"];
    live = {
      key: "k",
      at: NOW,
      orders: [order("a", "2026-10-28T10:30:00Z"), order("b", "2026-10-28T09:00:00Z")],
      floor: null,
      totals: null,
    };
  });

  afterEach(() => {
    mounted?.unmount();
    mounted = null;
  });

  function tabs() {
    return [...mounted!.container.querySelectorAll<HTMLAnchorElement>("a.pos-tab")];
  }

  it("billing staff: Billing · Open orders · Bills · Day (no Floor tab), the open count and how many are late", () => {
    mounted = mount(PosTopBar, {});
    expect(tabs().map((t) => t.firstChild?.textContent)).toEqual(["Billing", "Open orders", "Bills", "Day"]);
    const open = tabs()[1];
    expect(open.getAttribute("href")).toBe("/pos/open?from=counter");
    expect(open.querySelector(".pos-tab__count")?.textContent).toBe("2");
    expect(open.querySelector(".pos-tab__late")?.textContent).toBe("1 late");
    expect(tabs()[0].getAttribute("aria-current")).toBe("page");
    expect(mounted.container.querySelector(".brand-lockup strong")?.textContent).toBe("Big Day Cafe");
  });

  it("keeps Billing lit on a ticket, and Open orders goes back there", () => {
    pathname = "/pos/ticket/o1";
    mounted = mount(PosTopBar, { subtitle: "Table T4" });
    expect(tabs()[0].getAttribute("aria-current")).toBe("page");
    expect(tabs()[1].getAttribute("href")).toBe("/pos/open?from=counter");
    expect(mounted.container.querySelector(".brand-lockup span")?.textContent).toBe("Table T4");
  });

  it("the Floor (All tables) counts as Billing for billing staff", () => {
    pathname = "/pos/floor";
    mounted = mount(PosTopBar, {});
    expect(tabs()[0].textContent).toContain("Billing");
    expect(tabs()[0].getAttribute("aria-current")).toBe("page");
  });

  it("a waiter who can't bill: no Billing tab, the ticket belongs to Floor; no Bills / Day", () => {
    role = "waiter";
    frame = { ...frame!, waitersCanBill: false };
    pathname = "/pos/ticket/o1";
    mounted = mount(PosTopBar, {});
    expect(tabs().map((t) => t.firstChild?.textContent)).toEqual(["Floor", "Open orders"]);
    expect(tabs()[0].getAttribute("aria-current")).toBe("page");
    expect(tabs()[1].getAttribute("href")).toBe("/pos/open?from=floor");
  });

  it("leaves out modules the plan doesn't have, and the count when nothing is open", () => {
    frame = { shopName: null, waitersCanBill: true };
    features = ["billing.pos", "billing.bills"];
    live = { key: "k", at: NOW, orders: [], floor: null, totals: null };
    pathname = "/pos/bills";
    mounted = mount(PosTopBar, { children: createElement("button", { id: "page-extra" }, "Unpaid") });
    expect(tabs().map((t) => t.firstChild?.textContent)).toEqual(["Billing", "Open orders", "Bills"]);
    expect(mounted.container.querySelector(".pos-tab__count")).toBeNull();
    expect(mounted.container.querySelector("#page-extra")).not.toBeNull();
    expect(mounted.container.querySelector(".brand-lockup strong")?.textContent).toBe("democafe");
  });

  it("hides Floor, Bills and Day until the switches are known (no flash of switched-off tabs)", () => {
    features = null;
    role = "waiter";
    frame = { ...frame!, waitersCanBill: false };
    mounted = mount(PosTopBar, {});
    expect(tabs().map((t) => t.firstChild?.textContent)).toEqual(["Open orders"]);
    mounted.unmount();
    role = "manager";
    frame = { ...frame!, waitersCanBill: true };
    mounted = mount(PosTopBar, {});
    expect(tabs().map((t) => t.firstChild?.textContent)).toEqual(["Billing", "Open orders"]);
  });

  it("a waiter in a shop without Tables: no Floor tab, Open orders only", () => {
    role = "waiter";
    frame = { ...frame!, waitersCanBill: false };
    features = ["billing.pos", "billing.bills"];
    pathname = "/pos/open";
    mounted = mount(PosTopBar, {});
    expect(tabs().map((t) => t.firstChild?.textContent)).toEqual(["Open orders"]);
  });

  it("Shortcuts only where the page has a list", () => {
    mounted = mount(PosTopBar, {});
    expect(mounted.container.querySelector('[aria-label="Keyboard shortcuts"]')).toBeNull();
    mounted.unmount();
    const onHelp = vi.fn();
    mounted = mount(PosTopBar, { onHelp });
    expect(mounted.container.querySelector('[aria-label="Keyboard shortcuts"]')).not.toBeNull();
  });
});
