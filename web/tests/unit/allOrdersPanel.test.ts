// Admin → Orders → All orders (docs/v2/types/reporting.md § Orders history "UI"): filters, state
// chips with counts, summary strip, cards (bill link / no bill), Load more, empty and error states.
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// One router object, like Next's (a new one per render would re-run every effect that uses it).
const nav = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }));

vi.mock("next/navigation", () => ({ useRouter: () => nav }));

import { AllOrdersPanel } from "@/components/admin/AllOrdersPanel";
import { formatMoney } from "@/lib/admin/dayReport";
import type { OrderHistoryRow } from "@/lib/admin/ordersHistory";
import { clearSession, setSession } from "@/lib/admin/session";
import { todayYmd } from "@/lib/datetime";

import { click, flush, mount, type Mounted } from "./renderHelpers";

const BILL_ID = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b";

function order(id: string, over: Partial<OrderHistoryRow> = {}): OrderHistoryRow {
  return {
    id,
    number: `ORD-${id}`,
    state: "paid",
    status: "billed",
    table_label: "T4",
    token_label: "",
    is_parcel: false,
    is_quick_bill: false,
    taken_by: { id: "u-anu", username: "anu", role: "waiter" },
    created_at: "2026-10-31T06:35:00Z",
    paid_at: "2026-10-31T07:11:00Z",
    bill_printed_at: null,
    items: [
      { name: "Chicken biriyani", quantity: "2.000", modifiers: ["Extra raita"] },
      { name: "Lime soda", quantity: "1.000", modifiers: [] },
    ],
    items_more: 0,
    quantity: "3.000",
    total: "340.00",
    amount_due: "0.00",
    currency_code: "INR",
    payments: [{ method: "upi", amount: "340.00" }],
    bill: { id: BILL_ID, number: "INV-12", count: 1 },
    minutes_to_paid: 36,
    kitchen_minutes: 22,
    kitchen_slow: true,
    discount: "0.00",
    voided_items: 0,
    reprints: 0,
    sent_to_kitchen: true,
    ...over,
  };
}

const META = {
  count: 3,
  limit: 60,
  offset: 0,
  date_from: "2026-10-31",
  date_to: "2026-10-31",
  timezone: "Asia/Kolkata",
  counts: { all: 64, open: 5, unpaid: 3, paid: 54, cancelled: 2 },
  summary: {
    paid_total: "18450.00",
    paid_orders: 54,
    average_bill: "341.67",
    usual_minutes_to_paid: 24,
    usual_kitchen_minutes: 11,
    currency_code: "INR",
  },
};

const STAFF = [
  { id: "u-anu", username: "anu", role: "waiter", is_active: true },
  { id: "u-kit", username: "cook", role: "kitchen", is_active: true },
];

function ok(data: unknown, meta: Record<string, unknown> = {}) {
  return new Response(JSON.stringify({ ok: true, data, meta: { request_id: "r", ...meta } }), { status: 200 });
}

function fail(status: number, message: string, requestId = "req-42") {
  return new Response(
    JSON.stringify({ ok: false, error: { code: "server_error", message }, meta: { request_id: requestId } }),
    { status },
  );
}

type Answer = (q: URLSearchParams) => Response;

let view: Mounted | null = null;
let fetchMock: ReturnType<typeof vi.fn>;
let ordersAnswer: Answer;
let staffAnswer: () => Response;

beforeEach(() => {
  setSession("democafe", "tok-a", { id: "o1", email: "o@x.test", role: "owner" });
  nav.replace.mockReset();
  ordersAnswer = (q) => {
    const offset = Number(q.get("offset"));
    if (offset === 0) {
      return ok(
        [
          order("1"),
          order("2", {
            state: "open",
            status: "in_kitchen",
            table_label: "",
            token_label: "Token 7",
            paid_at: null,
            payments: [],
            bill: null,
            minutes_to_paid: null,
            kitchen_minutes: null,
            kitchen_slow: false,
            sent_to_kitchen: false,
          }),
        ],
        META,
      );
    }
    return ok(
      [
        order("3", {
          state: "cancelled",
          status: "cancelled",
          paid_at: null,
          payments: [],
          bill: null,
          minutes_to_paid: null,
          kitchen_minutes: null,
          kitchen_slow: false,
        }),
      ],
      { ...META, offset },
    );
  };
  staffAnswer = () => ok(STAFF);
  fetchMock = vi.fn((url: string) => {
    if (url.includes("/staff/")) return Promise.resolve(staffAnswer());
    if (url.includes("/reporting/orders/")) return Promise.resolve(ordersAnswer(new URLSearchParams(url.split("?")[1])));
    return Promise.resolve(ok([]));
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  view?.unmount();
  view = null;
  clearSession();
});

async function settle() {
  for (let i = 0; i < 4; i++) await flush();
}

function orderCalls(): URLSearchParams[] {
  return (fetchMock.mock.calls as [string][])
    .map(([u]) => u)
    .filter((u) => u.includes("/reporting/orders/"))
    .map((u) => new URLSearchParams(u.split("?")[1]));
}

const lastCall = () => orderCalls().at(-1)!;

function button(root: HTMLElement, text: string, group?: string): HTMLButtonElement {
  const scope = group ? root.querySelector(`[role="group"][aria-label="${group}"]`)! : root;
  const found = [...scope.querySelectorAll("button")].find((b) => b.textContent?.trim().startsWith(text));
  if (!found) throw new Error(`no button ${text}`);
  return found as HTMLButtonElement;
}

function waiterSelect(root: HTMLElement): HTMLSelectElement | null {
  const label = [...root.querySelectorAll("label")].find((l) => l.textContent === "Waiter");
  return label ? (root.querySelector(`#${CSS.escape(label.htmlFor)}`) as HTMLSelectElement) : null;
}

function choose(select: HTMLSelectElement, value: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")?.set?.call(select, value);
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

describe("AllOrdersPanel", () => {
  it("loads today's orders: chips with counts, summary strip and the count line", async () => {
    view = mount(AllOrdersPanel, { enabled: true });
    await settle();
    const q = orderCalls()[0];
    expect(q.get("from")).toBe(todayYmd());
    expect(q.get("to")).toBe(todayYmd());
    expect(q.get("limit")).toBe("60");
    expect(q.get("offset")).toBe("0");
    expect(q.has("state")).toBe(false);

    const states = [...view.container.querySelectorAll('[aria-label="Order state"] button')];
    expect(states.map((b) => b.textContent)).toEqual(["All64", "Open5", "Unpaid3", "Paid54", "Cancelled2"]);
    expect(states[0].getAttribute("aria-pressed")).toBe("true");
    const kinds = [...view.container.querySelectorAll('[aria-label="Order type"] button')];
    expect(kinds.map((b) => b.textContent)).toEqual(["Table", "Token", "Parcel"]);

    const tiles = [...view.container.querySelectorAll(".orders-summary .dash-metric-card")].map((t) => [
      t.querySelector(".dash-metric-label")?.textContent,
      t.querySelector(".dash-metric-value")?.textContent,
      t.querySelector(".dash-metric-hint")?.textContent ?? null,
    ]);
    expect(tiles).toEqual([
      ["Paid", formatMoney("INR", "18450.00"), "54 orders"],
      ["Average bill", formatMoney("INR", "341.67"), null],
      ["Usual time to pay", "24 min", null],
      ["Usual kitchen time", "11 min", null],
    ]);
    expect(view.container.querySelector('.orders-count[role="status"]')?.textContent).toBe("Showing 2 of 3 orders");
  });

  it("a card with a bill is one link to Bills & refunds; without a bill it is not a link", async () => {
    view = mount(AllOrdersPanel, { enabled: true });
    await settle();
    const cards = [...view.container.querySelectorAll(".orders-card")];
    expect(cards).toHaveLength(2);

    const paid = cards[0] as HTMLAnchorElement;
    expect(paid.tagName).toBe("A");
    expect(paid.getAttribute("href")).toBe(`/admin/bills?bill=${BILL_ID}`);
    expect(paid.getAttribute("aria-label")).toBe("T4, Paid · UPI");
    expect(paid.querySelector(".orders-card-sub")?.textContent).toMatch(/^ORD-1 · anu · .+ → .+$/);
    expect(paid.querySelector(".orders-card-items")?.textContent).toBe(
      "2 × Chicken biriyani (Extra raita), 1 × Lime soda",
    );
    expect(paid.querySelector(".orders-card-mods")?.textContent).toBe(" (Extra raita)");
    expect(paid.querySelector(".orders-card-total")?.textContent).toBe(`3 items${formatMoney("INR", "340.00")}`);
    expect([...paid.querySelectorAll(".orders-tag")].map((t) => [t.textContent, t.getAttribute("data-tone")])).toEqual([
      ["Done in 36 min", "neutral"],
      ["Kitchen 22 min · slow", "warn"],
    ]);

    const open = cards[1];
    expect(open.tagName).toBe("ARTICLE");
    expect(open.querySelector("a")).toBeNull();
    expect(open.querySelector(".orders-card-place")?.textContent).toBe("Token 7");
    expect(open.querySelector(".orders-pill")?.textContent).toBe("Open");
    expect(open.querySelector(".orders-card-nobill")?.textContent).toBe("No bill yet");
  });

  it("without Bills & refunds no card is a link", async () => {
    view = mount(AllOrdersPanel, { enabled: true, billLinks: false });
    await settle();
    expect(view.container.querySelector("a.orders-card")).toBeNull();
    expect(view.container.querySelectorAll("article.orders-card")).toHaveLength(2);
  });

  it("Load more appends the next page; a cancelled total is struck through", async () => {
    view = mount(AllOrdersPanel, { enabled: true });
    await settle();
    click(button(view.container, "Load more"));
    await settle();
    expect(lastCall().get("offset")).toBe("2");
    const cards = [...view.container.querySelectorAll(".orders-card")];
    expect(cards).toHaveLength(3);
    const cancelled = cards[2];
    expect(cancelled.querySelector(".orders-pill")?.textContent).toBe("Cancelled");
    expect(cancelled.querySelector("s.orders-card-lost")?.textContent).toContain(formatMoney("INR", "340.00"));
    expect(cancelled.querySelector(".orders-card-nobill")?.textContent).toBe("No bill (cancelled)");
    expect([...cancelled.querySelectorAll(".orders-tag")].map((t) => t.textContent)).toEqual([
      "Sent to kitchen, then cancelled",
    ]);
    // Every order shown: no more Load more.
    expect([...view.container.querySelectorAll("button")].some((b) => b.textContent === "Load more")).toBe(false);
    expect(view.container.querySelector(".orders-count")?.textContent).toBe("3 orders");
  });

  it("state chips are single select; kind chips toggle; waiter filters by taken_by", async () => {
    view = mount(AllOrdersPanel, { enabled: true });
    await settle();

    click(button(view.container, "Unpaid", "Order state"));
    await settle();
    expect(lastCall().get("state")).toBe("unpaid");
    expect(button(view.container, "Unpaid", "Order state").getAttribute("aria-pressed")).toBe("true");
    expect(button(view.container, "All", "Order state").getAttribute("aria-pressed")).toBe("false");
    expect(lastCall().get("offset")).toBe("0");

    click(button(view.container, "Token", "Order type"));
    await settle();
    expect(lastCall().get("kind")).toBe("token");
    click(button(view.container, "Parcel", "Order type"));
    await settle();
    expect(lastCall().get("kind")).toBe("parcel");
    expect(button(view.container, "Token", "Order type").getAttribute("aria-pressed")).toBe("false");
    click(button(view.container, "Parcel", "Order type"));
    await settle();
    expect(lastCall().has("kind")).toBe(false);

    const select = waiterSelect(view.container)!;
    expect([...select.options].map((o) => [o.value, o.textContent])).toEqual([
      ["", "All"],
      ["u-anu", "anu"],
      ["none", "Not recorded"],
    ]);
    choose(select, "none");
    await settle();
    expect(lastCall().get("taken_by")).toBe("none");
    expect(lastCall().get("state")).toBe("unpaid");
  });

  it("hides the Waiter select when the staff list can't be read", async () => {
    staffAnswer = () => fail(403, "Forbidden");
    view = mount(AllOrdersPanel, { enabled: true });
    await settle();
    expect(waiterSelect(view.container)).toBeNull();
    expect(view.container.querySelectorAll(".orders-card")).toHaveLength(2);
  });

  it("empty dates say so; a narrowed list says to change the filters", async () => {
    ordersAnswer = () => ok([], { ...META, count: 0, counts: { all: 0, open: 0, unpaid: 0, paid: 0, cancelled: 0 } });
    view = mount(AllOrdersPanel, { enabled: true });
    await settle();
    expect(view.container.querySelector(".admin-empty-title")?.textContent).toBe("No orders on these dates");
    click(button(view.container, "Paid", "Order state"));
    await settle();
    expect(view.container.querySelector(".admin-empty-title")?.textContent).toBe("No orders match these filters");
  });

  it("shows the error with its Ref and tries again", async () => {
    ordersAnswer = () => fail(500, "Something broke", "req-42");
    view = mount(AllOrdersPanel, { enabled: true });
    await settle();
    const alert = view.container.querySelector('[role="alert"]');
    expect(alert?.textContent).toContain("Something broke");
    expect(alert?.textContent).toContain("req-42");
    expect(view.container.querySelector(".admin-empty-title")).toBeNull();

    ordersAnswer = () => ok([order("1")], { ...META, count: 1 });
    click(button(view.container, "Try again"));
    await settle();
    expect(view.container.querySelector('[role="alert"]')).toBeNull();
    expect(view.container.querySelectorAll(".orders-card")).toHaveLength(1);
  });

  it("goes to the login page on 401", async () => {
    clearSession();
    ordersAnswer = () => fail(401, "Authentication credentials were not provided.");
    view = mount(AllOrdersPanel, { enabled: true });
    await settle();
    expect(nav.replace).toHaveBeenCalledWith("/admin/login");
  });

  it("does nothing until enabled", async () => {
    view = mount(AllOrdersPanel, { enabled: false });
    await settle();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(view.container.querySelector(".admin-list-skeleton")).not.toBeNull();
  });
});
