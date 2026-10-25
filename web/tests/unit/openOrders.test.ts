// Open orders screen (/pos/open): item lines, card states, notes, the checkout call and the card
// (docs/v2/types/quick-bill.md § Open orders screen).
import { afterEach, describe, expect, it, vi } from "vitest";

import { OpenOrderCard } from "@/components/pos/OpenOrderCard";
import { formatCurrency } from "@/lib/money";
import { ApiError } from "@/lib/pos/api";
import {
  cardBilling,
  checkoutBody,
  checkoutDoneText,
  checkoutFailure,
  checkoutFailureNote,
  IDLE_CARD,
  nextCardState,
  openOrderItems,
  openOrderName,
  postCheckout,
  pruneCards,
  qtyText,
  RECONNECT_TEXT,
  TOTAL_CHANGED_TEXT,
  withPreviewTotal,
  type CardState,
  type OpenOrder,
} from "@/lib/pos/openOrders";
import type { OrderLine } from "@/lib/pos/types";

import { click, mount, type Mounted } from "./renderHelpers";

function line(id: string, extra: Partial<OrderLine> = {}): OrderLine {
  return { id, name_snapshot: `Dish ${id}`, quantity: "1", unit_price: "50.00", status: "pending", invoice: null, ...extra };
}

const PREVIEW = {
  subtotal: "390.00",
  packing_charge_amount: "0.00",
  service_charge_amount: "0.00",
  tax_amount: "19.50",
  round_off: "0.50",
  total: "410.00",
  currency_code: "INR",
};

function order(id: string, extra: Partial<OpenOrder> = {}): OpenOrder {
  return {
    id,
    number: `ORD-${id}`,
    status: "open",
    table: null,
    table_label: "Counter",
    invoice: null,
    lines: [line(`${id}a`)],
    token_number: 14,
    token_label: "Token 14",
    created_at: "2026-10-25T10:00:00Z",
    bill_preview: PREVIEW,
    ...extra,
  };
}

const NOW = Date.parse("2026-10-25T10:20:00Z");
const money = (v: string | number | null | undefined, cur: string) => formatCurrency(v, cur);

describe("item lines", () => {
  it("'2 × Name', void lines left out, modifiers kept apart", () => {
    const { items, more } = openOrderItems({
      lines: [
        line("a", { name_snapshot: "Chicken biryani", quantity: "2" }),
        line("b", { name_snapshot: "Tea", status: "void" }),
        line("c", {
          name_snapshot: "Masala dosa",
          modifiers: [{ name: "Extra cheese", price: "20.00" }, { name: "Mild" }],
        }),
      ],
    });
    expect(items.map((i) => i.text)).toEqual(["2 × Chicken biryani", "1 × Masala dosa"]);
    expect(items[1].modifiers).toEqual(["Extra cheese", "Mild"]);
    expect(more).toBe(0);
  });

  it("merges the same dish with the same options; keeps different options apart", () => {
    const { items } = openOrderItems({
      lines: [
        line("a", { name_snapshot: "Tea", quantity: "1" }),
        line("b", { name_snapshot: "Juice", modifiers: [{ name: "No ice" }] }),
        line("c", { name_snapshot: "Tea", quantity: "2.000" }),
        line("d", { name_snapshot: "Juice" }),
      ],
    });
    expect(items.map((i) => i.text)).toEqual(["3 × Tea", "1 × Juice", "1 × Juice"]);
    expect(items.map((i) => i.modifiers)).toEqual([[], ["No ice"], []]);
  });

  it("collapses long tickets into '+ N more'", () => {
    const lines = Array.from({ length: 11 }, (_, i) => line(`l${i}`, { name_snapshot: `Dish ${i}` }));
    const { items, more } = openOrderItems({ lines }, 8);
    expect(items).toHaveLength(7);
    expect(more).toBe(4);
    expect(openOrderItems({ lines: lines.slice(0, 8) }, 8)).toMatchObject({ more: 0 });
    expect(openOrderItems({ lines: [] }).items).toEqual([]);
  });

  it("formats quantities without trailing zeros", () => {
    expect(qtyText(2)).toBe("2");
    expect(qtyText(0.5)).toBe("0.5");
    expect(qtyText(1.2345)).toBe("1.235");
  });
});

describe("what a card offers", () => {
  it("no preview → No items; no rights → no buttons; offline → buttons off", () => {
    expect(cardBilling(order("a"), { canBill: true, online: true })).toBe("bill");
    expect(cardBilling(order("a", { bill_preview: null }), { canBill: true, online: true })).toBe("no_items");
    expect(cardBilling(order("a", { bill_preview: null }), { canBill: false, online: false })).toBe("no_items");
    expect(cardBilling(order("a"), { canBill: false, online: true })).toBe("no_rights");
    expect(cardBilling(order("a"), { canBill: true, online: false })).toBe("offline");
  });
});

describe("card states", () => {
  const cash = { action: "pay", method: "cash" } as const;

  it("a tap makes it busy; a second tap while busy changes nothing", () => {
    const busy = nextCardState(IDLE_CARD, { type: "tap", tap: cash });
    expect(busy).toEqual({ busy: cash, notice: null });
    expect(nextCardState(busy, { type: "tap", tap: { action: "bill" } })).toBe(busy);
  });

  it("total changed → 'Total changed — tap again'; the next tap clears it", () => {
    const busy = nextCardState(IDLE_CARD, { type: "tap", tap: cash });
    const changed = nextCardState(busy, { type: "failed", failure: { kind: "total_changed", total: "420.00" } });
    expect(changed).toEqual({ busy: null, notice: { tone: "changed", text: TOTAL_CHANGED_TEXT } });
    expect(nextCardState(changed, { type: "tap", tap: cash }).notice).toBeNull();
  });

  it("errors stay on the card; already billed / gone clear it (the page says why)", () => {
    const busy: CardState = { busy: cash, notice: null };
    expect(nextCardState(busy, { type: "failed", failure: { kind: "error", message: "Nope (Ref: r1)" } })).toEqual({
      busy: null,
      notice: { tone: "error", text: "Nope (Ref: r1)" },
    });
    expect(nextCardState(busy, { type: "failed", failure: { kind: "offline" } }).notice?.text).toContain(
      RECONNECT_TEXT.toLowerCase(),
    );
    expect(nextCardState(busy, { type: "failed", failure: { kind: "already_billed" } })).toEqual(IDLE_CARD);
    expect(nextCardState(busy, { type: "failed", failure: { kind: "not_found" } })).toEqual(IDLE_CARD);
  });

  it("classifies API errors", () => {
    expect(checkoutFailure(new ApiError(409, "total_changed", "x", "r", { total: "420.00", expected_total: "410.00" }))).toEqual({
      kind: "total_changed",
      total: "420.00",
    });
    expect(checkoutFailure(new ApiError(409, "already_billed", "x", "r", { invoice_id: "inv" }))).toEqual({
      kind: "already_billed",
    });
    expect(checkoutFailure(new ApiError(404, "not_found", "x"))).toEqual({ kind: "not_found" });
    expect(checkoutFailure(new ApiError(0, "network_error", "x"))).toEqual({ kind: "offline" });
    expect(checkoutFailure(new ApiError(403, "bill_forbidden", "No rights (Ref: r9)", "r9"))).toEqual({
      kind: "error",
      message: "No rights (Ref: r9)",
    });
    expect(checkoutFailure(new Error("boom"))).toMatchObject({ kind: "error" });
  });

  it("puts the server's new total on the card and prunes gone cards", () => {
    const list = [order("a"), order("b")];
    const next = withPreviewTotal(list, "b", "420.00");
    expect(next[1].bill_preview?.total).toBe("420.00");
    expect(next[0]).toBe(list[0]);
    expect(withPreviewTotal([order("c", { bill_preview: null })], "c", "1.00")[0].bill_preview).toBeNull();

    const cards: Record<string, CardState> = {
      a: { busy: null, notice: { tone: "error", text: "x" } },
      gone: { busy: null, notice: null },
      waiting: { busy: cash, notice: null },
    };
    expect(Object.keys(pruneCards(cards, [order("a")]))).toEqual(["a", "waiting"]);
  });
});

describe("notes and the request body", () => {
  it("names the order by token, label or number", () => {
    expect(openOrderName(order("a"))).toBe("Token 14");
    expect(openOrderName(order("a", { token_label: "", token_number: 7 }))).toBe("Token 7");
    expect(openOrderName(order("a", { token_label: "", token_number: null, table_label: "T4" }))).toBe("T4");
    expect(openOrderName(order("a", { token_label: "", token_number: null, table_label: "" }))).toBe("ORD-a");
  });

  it("says what happened", () => {
    expect(checkoutDoneText(order("a"), { action: "pay", method: "cash" }, "₹410.00")).toBe("Token 14 paid · ₹410.00 cash");
    expect(checkoutDoneText(order("a"), { action: "pay", method: "upi" }, "₹410.00")).toBe("Token 14 paid · ₹410.00 UPI");
    expect(checkoutDoneText(order("a"), { action: "bill" }, "₹410.00")).toBe("Token 14: bill printed — it's in Unpaid bills");
    expect(checkoutFailureNote(order("a"), { kind: "already_billed" })).toContain("already billed");
    expect(checkoutFailureNote(order("a"), { kind: "not_found" })).toContain("no longer open");
    expect(checkoutFailureNote(order("a"), { kind: "total_changed", total: null })).toBeNull();
  });

  it("builds the checkout body (Card sends no reference)", () => {
    expect(checkoutBody({ action: "pay", method: "card" }, "410.00")).toEqual({
      action: "pay",
      payment: { method: "card" },
      expected_total: "410.00",
    });
    expect(checkoutBody({ action: "bill" }, "410.00")).toEqual({ action: "bill", expected_total: "410.00" });
  });
});

describe("POST /orders/<id>/checkout/", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends the Idempotency-Key and reads bill_print_skipped", async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: "",
      json: async () => ({ ok: true, data: { order: { id: "o1" }, invoice: { id: "inv1", total: "410.00" } }, meta: { bill_print_skipped: true } }),
    }));
    vi.stubGlobal("fetch", fetchMock);
    const res = await postCheckout("o1", { action: "pay", method: "cash" }, "410.00", "key-1");
    expect(res.printSkipped).toBe(true);
    expect(res.data.invoice.id).toBe("inv1");
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/orders\/o1\/checkout\/$/);
    expect(init.method).toBe("POST");
    expect((init.headers as Record<string, string>)["Idempotency-Key"]).toBe("key-1");
    expect(JSON.parse(String(init.body))).toEqual({ action: "pay", payment: { method: "cash" }, expected_total: "410.00" });
  });

  it("never queues: offline throws network_error without a request", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    await expect(postCheckout("o1", { action: "bill" }, "410.00", "k")).rejects.toMatchObject({ code: "network_error" });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("Open order card", () => {
  let mounted: Mounted | null = null;
  afterEach(() => {
    mounted?.unmount();
    mounted = null;
    document.body.innerHTML = "";
  });

  function render(extra: Partial<Parameters<typeof OpenOrderCard>[0]> = {}) {
    const onTap = vi.fn();
    mounted = mount(OpenOrderCard, {
      order: order("o1", {
        created_at: "2026-10-25T09:45:00Z",
        taken_by: { id: "u", username: "Anu", role: "waiter" },
        lines: [line("x", { name_snapshot: "Chicken biryani", quantity: "2", modifiers: [{ name: "Extra raita" }] })],
      }),
      now: NOW,
      state: IDLE_CARD,
      billing: "bill",
      money,
      onTap,
      ...extra,
    });
    return { onTap, root: mounted.container };
  }

  function buttons(root: HTMLElement): string[] {
    return Array.from(root.querySelectorAll("button")).map((b) => (b.textContent || "").trim());
  }

  it("shows title, late age, items, total and the four buttons; the title opens the ticket", () => {
    const { onTap, root } = render();
    const link = root.querySelector("a")!;
    expect(link.textContent).toBe("Token 14 · Counter");
    expect(link.getAttribute("href")).toBe("/pos/ticket/o1");
    expect(root.querySelector("article")!.className).toContain("is-late");
    expect(root.querySelector(".open-order__age")!.textContent).toBe("Late, 35 min · Anu");
    expect(root.querySelector(".open-order__items")!.textContent).toBe("2 ×Chicken biryaniExtra raita");
    expect(root.querySelector(".open-order__total strong")!.textContent).toBe(formatCurrency("410.00", "INR"));
    expect(buttons(root)).toEqual(["Cash", "UPI", "Card", "Print bill (pay later)"]);
    click(Array.from(root.querySelectorAll("button"))[2]);
    expect(onTap).toHaveBeenCalledWith({ action: "pay", method: "card" });
    click(Array.from(root.querySelectorAll("button"))[3]);
    expect(onTap).toHaveBeenCalledWith({ action: "bill" });
  });

  it("busy: buttons off, the tapped one says Saving…", () => {
    const { root } = render({ state: { busy: { action: "pay", method: "upi" }, notice: null } });
    expect(buttons(root)).toEqual(["Cash", "Saving…", "Card", "Print bill (pay later)"]);
    expect(Array.from(root.querySelectorAll("button")).every((b) => b.disabled)).toBe(true);
    expect(root.querySelector("article")!.getAttribute("aria-busy")).toBe("true");
  });

  it("total changed note, offline, no rights and no items", () => {
    let r = render({ state: { busy: null, notice: { tone: "changed", text: TOTAL_CHANGED_TEXT } } });
    expect(r.root.querySelector(".open-order__notice")!.textContent).toBe(TOTAL_CHANGED_TEXT);
    mounted!.unmount();

    r = render({ billing: "offline" });
    expect(Array.from(r.root.querySelectorAll("button")).every((b) => b.disabled)).toBe(true);
    expect(r.root.textContent).toContain(RECONNECT_TEXT);
    mounted!.unmount();

    r = render({ billing: "no_rights" });
    expect(r.root.querySelectorAll("button")).toHaveLength(0);
    expect(r.root.querySelector(".open-order__total")).not.toBeNull();
    mounted!.unmount();

    mounted = mount(OpenOrderCard, {
      order: order("o2", { lines: [], bill_preview: null }),
      now: NOW,
      state: IDLE_CARD,
      billing: "no_items",
      money,
      onTap: vi.fn(),
    });
    expect(mounted.container.textContent).toContain("No items");
    expect(mounted.container.querySelectorAll("button")).toHaveLength(0);
    expect(mounted.container.querySelector(".open-order__total")).toBeNull();
  });
});
