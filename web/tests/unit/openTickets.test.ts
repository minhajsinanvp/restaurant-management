// Quick bill, shop without tables: Open tickets menu + name menu
// (docs/v2/types/quick-bill.md § Open tickets and the name menu).
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const router = { push: vi.fn(), replace: vi.fn(), refresh: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/pos/offline/outbox", () => ({
  listOutboxJobs: vi.fn(async () => []),
  isMoneyJob: () => false,
}));
const openAdminFromPos = vi.fn();
vi.mock("@/lib/surfaceHandoff", () => ({
  canUseAdminSurface: (role: string | null | undefined) => role === "owner" || role === "manager",
  openAdminFromPos: (...args: unknown[]) => openAdminFromPos(...args),
}));

import { OpenTicketsMenu } from "@/components/pos/OpenTickets";
import { StaffMenu } from "@/components/pos/StaffMenu";
import {
  openTicketItems,
  openTicketsWithoutBill,
  openTicketTitle,
  orderHasNoBill,
} from "@/lib/pos/openTickets";
import type { Order, OrderLine } from "@/lib/pos/types";

import { click, mount, type Mounted } from "./renderHelpers";

function line(id: string, extra: Partial<OrderLine> = {}): OrderLine {
  return { id, name_snapshot: `Dish ${id}`, quantity: "1", unit_price: "50.00", status: "pending", invoice: null, ...extra };
}

function order(id: string, extra: Partial<Order> = {}): Order {
  return {
    id,
    number: `ORD-${id}`,
    status: "open",
    table: null,
    table_label: "Counter",
    invoice: null,
    lines: [line(`${id}a`)],
    token_number: null,
    token_label: "",
    created_at: "2026-10-25T10:00:00Z",
    ...extra,
  };
}

const NOW = Date.parse("2026-10-25T10:20:00Z");

describe("open tickets: which orders count", () => {
  it("only open orders with no bill on the order or its lines", () => {
    expect(orderHasNoBill(order("a"))).toBe(true);
    expect(orderHasNoBill(order("b", { invoice: "inv1" }))).toBe(false);
    expect(orderHasNoBill(order("c", { lines: [line("x"), line("y", { invoice: "inv2" })] }))).toBe(false);
    // A void line that was on a bill doesn't make the order billed.
    expect(orderHasNoBill(order("d", { lines: [line("x"), line("y", { status: "void", invoice: "inv3" })] }))).toBe(true);
  });

  it("drops closed statuses and sorts newest first", () => {
    const list = openTicketsWithoutBill([
      order("old", { created_at: "2026-10-25T09:00:00Z" }),
      order("paid", { status: "billed" }),
      order("printed", { invoice: "inv9" }),
      order("new", { created_at: "2026-10-25T10:15:00Z", status: "in_kitchen" }),
    ]);
    expect(list.map((o) => o.id)).toEqual(["new", "old"]);
  });

  it("names and counts a ticket", () => {
    expect(openTicketTitle(order("a", { token_label: "Token 14" }))).toBe("Token 14 · Counter");
    expect(openTicketTitle(order("a", { token_number: 7, table_label: "Takeaway" }))).toBe("Token 7 · Takeaway");
    expect(openTicketTitle(order("a", { table_label: "" }))).toBe("ORD-a");
    expect(openTicketItems(order("a", { lines: [line("x", { quantity: "2" }), line("y"), line("z", { status: "void" })] }))).toBe(
      "3 items",
    );
    expect(openTicketItems(order("a"))).toBe("1 item");
    expect(openTicketItems(order("a", { lines: [] }))).toBe("No items");
  });
});

let mounted: Mounted | null = null;
afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
  router.replace.mockReset();
  openAdminFromPos.mockReset();
});

function button(text: string | RegExp): HTMLButtonElement {
  const found = Array.from(document.querySelectorAll("button")).find((b) =>
    typeof text === "string" ? (b.textContent || "").trim() === text : text.test(b.textContent || ""),
  );
  if (!found) throw new Error(`No button ${String(text)}`);
  return found;
}

describe("Open tickets menu", () => {
  it("is hidden when nothing is open", () => {
    mounted = mount(OpenTicketsMenu, { orders: [], now: NOW, onPick: () => {} });
    expect(mounted.container.innerHTML).toBe("");
  });

  it("shows the count, the late ones, and opens a ticket from the list", () => {
    const onPick = vi.fn();
    const late = order("late", { token_label: "Token 9", created_at: "2026-10-25T09:40:00Z", taken_by: { id: "u", username: "Ravi", role: "cashier" } });
    const fresh = order("fresh", { token_label: "Token 15", table_label: "Takeaway", created_at: "2026-10-25T10:16:00Z" });
    mounted = mount(OpenTicketsMenu, { orders: [fresh, late], now: NOW, onPick });
    const btn = button(/Open tickets/);
    expect(btn.textContent).toContain("2");
    expect(btn.textContent).toContain("· 1 late");
    expect(btn.className).toContain("has-late");

    click(btn);
    const rows = Array.from(document.querySelectorAll(".open-ticket"));
    expect(rows.map((r) => r.querySelector(".unpaid-bill__name")?.textContent)).toEqual(["Token 15 · Takeaway", "Token 9 · Counter"]);
    expect(rows[1].className).toContain("is-late");
    expect(rows[1].querySelector(".unpaid-bill__age")?.textContent).toBe("40 min · Ravi");

    click(rows[1]);
    expect(onPick).toHaveBeenCalledWith(late);
    expect(document.querySelector(".open-ticket")).toBeNull();
  });
});

describe("name menu", () => {
  type Call = { url: string; method: string };
  let calls: Call[] = [];
  let onDuty: boolean;

  beforeEach(() => {
    calls = [];
    onDuty = false;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit = {}) => {
        calls.push({ url, method: init.method || "GET" });
        const data = url.endsWith("/shifts/me/") ? (onDuty ? { id: "s1" } : null) : {};
        return { ok: true, status: 200, statusText: "", json: async () => ({ ok: true, data }) };
      }),
    );
  });

  async function settle() {
    await act(async () => {
      await new Promise((r) => setTimeout(r, 0));
    });
  }

  it("clocks in, then reads Clock out", async () => {
    const onNote = vi.fn();
    mounted = mount(StaffMenu, { name: "e2e_cash", role: "cashier", onNote, onError: () => {} });
    await settle();
    click(button(/e2e_cash/));
    expect(document.body.textContent).not.toContain("Admin");
    click(button(/Clock in/));
    await settle();
    expect(calls.some((c) => c.url.endsWith("/shifts/clock-in/") && c.method === "POST")).toBe(true);
    expect(onNote).toHaveBeenCalledWith("Clocked in");
    click(button(/e2e_cash/));
    expect(button(/Clock out/)).toBeTruthy();
  });

  it("owners get Admin; Sign out ends the session and goes to login", async () => {
    onDuty = true;
    mounted = mount(StaffMenu, { name: "owner", role: "owner", onNote: () => {}, onError: () => {} });
    await settle();
    click(button(/owner/));
    expect(button(/Clock out/)).toBeTruthy();
    click(button(/Admin/));
    click(button(/owner/));
    click(button(/Sign out/));
    await settle();
    await settle();
    expect(calls.some((c) => c.url.endsWith("/auth/logout/") && c.method === "POST")).toBe(true);
    expect(router.replace).toHaveBeenCalledWith("/pos/login");
  });
});
