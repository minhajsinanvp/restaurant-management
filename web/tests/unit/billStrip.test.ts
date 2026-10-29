// Billing screen's bill strip (docs/v2/types/quick-bill.md § Bill strip).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { shortAge, stripAmounts, stripPrinted, stripTables, stripTakeaways } from "@/lib/pos/billStrip";
import type { LiveFloor } from "@/lib/pos/liveFloor";
import type { FloorRow, Order, OrderLine } from "@/lib/pos/types";

const router = { push: vi.fn(), replace: vi.fn(), refresh: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

let live: LiveFloor | null = null;
const refreshLiveFloor = vi.fn(async () => {});
vi.mock("@/lib/pos/liveFloor", () => ({
  useLiveFloor: () => live,
  refreshLiveFloor: (...args: unknown[]) => refreshLiveFloor(...(args as [])),
}));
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
  usePosSession: () => ({ ready: true, token: "t", slug: "democafe", user: { id: "u1", email: "u@x", role } }),
}));
const mutateOrQueue = vi.fn();
vi.mock("@/lib/pos/offline/mutate", () => ({ mutateOrQueue: (...args: unknown[]) => mutateOrQueue(...args) }));
vi.mock("@/lib/pos/offline/pendingTables", () => ({ getPendingTable: vi.fn(async () => null) }));

import { BillStrip } from "@/components/pos/BillStrip";

import { click, flush, mount, type Mounted } from "./renderHelpers";

const NOW = Date.parse("2026-10-28T10:40:00Z");

function line(id: string, extra: Partial<OrderLine> = {}): OrderLine {
  return { id, name_snapshot: `Dish ${id}`, quantity: "1", unit_price: "50.00", status: "pending", invoice: null, ...extra };
}

function order(id: string, extra: Partial<Order> = {}): Order {
  return {
    id,
    number: `ORD-${id}`,
    status: "open",
    table: null,
    table_label: "Takeaway",
    invoice: null,
    lines: [line(`${id}a`)],
    token_number: null,
    token_label: "",
    created_at: "2026-10-28T10:30:00Z",
    ...extra,
  };
}

function row(code: string, status: FloorRow["table"]["status"], extra: Partial<FloorRow> = {}): FloorRow {
  return {
    table: { id: `t-${code}`, code, name: code, display_name: code, capacity: 4, status },
    current_order_id: null,
    current_order_number: null,
    ...extra,
  };
}

describe("shortAge", () => {
  it("reads like the chips: now, minutes, hours, days", () => {
    expect(shortAge("2026-10-28T10:39:30Z", NOW)).toBe("now");
    expect(shortAge("2026-10-28T10:28:00Z", NOW)).toBe("12m");
    expect(shortAge("2026-10-28T09:35:00Z", NOW)).toBe("1h 5m");
    expect(shortAge("2026-10-25T10:40:00Z", NOW)).toBe("3d");
  });

  it("is empty when the API sends no time", () => {
    expect(shortAge(undefined, NOW)).toBe("");
    expect(shortAge("not a date", NOW)).toBe("");
  });
});

describe("stripTakeaways", () => {
  it("keeps open takeaways only, tokens first in number order", () => {
    const chips = stripTakeaways(
      [
        order("a", { token_number: 23, token_label: "Token 23" }),
        order("b", { table: "t-T1", table_label: "T1" }),
        order("c", { token_number: 21, token_label: "Token 21", lines: [line("c1", { quantity: "2" }), line("c2")] }),
        order("d", { status: "billed", token_number: 22, token_label: "Token 22" }),
      ],
      NOW,
    );
    expect(chips.map((c) => c.code)).toEqual(["#21", "#23"]);
    expect(chips[0]).toMatchObject({ orderId: "c", sub: "3 items", age: "10m", late: false });
    expect(chips[0].label).toBe("Token 21, 3 items, open 10 minutes");
  });

  it("uses the order number when the shop has no tokens, and marks 30 min as late", () => {
    const [chip] = stripTakeaways([order("e", { created_at: "2026-10-28T10:05:00Z" })], NOW);
    expect(chip).toMatchObject({ code: "ORD-e", age: "35m", late: true });
    expect(chip.label).toBe("Takeaway ORD-e, 1 item, open 35 minutes, late");
  });
});

describe("stripTakeaways: empty ones (quick-bill.md § Leaving an empty bill)", () => {
  it("leaves out a takeaway with no items, unless it is the bill on the right", () => {
    const list = [
      order("full"),
      order("empty", { lines: [] }),
      order("voided", { lines: [line("v1", { status: "void" })] }),
    ];
    expect(stripTakeaways(list, NOW).map((c) => c.orderId)).toEqual(["full"]);
    expect(stripTakeaways(list, NOW, new Map(), new Set(), "empty").map((c) => c.orderId)).toEqual(["full", "empty"]);
  });
});

describe("stripTables", () => {
  it("a table whose order has no items looks free, and a tap still opens that order", () => {
    const orders = [order("o6", { table: "t-T6", table_label: "T6", lines: [], created_at: "2026-10-28T09:00:00Z" })];
    const rows = [row("T6", "occupied", { current_order_id: "o6" })];
    const [chip] = stripTables(rows, orders, NOW);
    expect(chip).toMatchObject({ kind: "free", sub: "Free · 4", age: "", late: false, orderId: "o6" });
    // The bill on the right now: shown as it is.
    const [active] = stripTables(rows, orders, NOW, new Map(), new Set(), "o6");
    expect(active).toMatchObject({ kind: "busy", sub: "No items", late: true });
  });

  it("free, busy, joined, reserved, blocked and in-use tables", () => {
    const orders = [order("o4", { table: "t-T4", table_label: "T4+T5", created_at: "2026-10-28T10:00:00Z" })];
    const chips = stripTables(
      [
        row("T1", "free"),
        row("T4", "occupied", { current_order_id: "o4", joined_with: ["T5"] }),
        row("T5", "occupied", { current_order_id: "o4", is_linked: true, joined_with: ["T4"] }),
        row("T3", "reserved"),
        row("T9", "blocked"),
        row("T8", "occupied"),
      ],
      orders,
      NOW,
    );
    expect(chips.map((c) => [c.code, c.kind, c.sub, c.age, c.late])).toEqual([
      ["T1", "free", "Free · 4", "", false],
      ["T4", "busy", "1 item", "40m", true],
      ["T5", "busy", "With T4", "40m", true],
      ["T3", "reserved", "Reserved", "", false],
      ["T9", "blocked", "Blocked", "", false],
      ["T8", "busy", "In use", "", false],
    ]);
    expect(chips[1].orderId).toBe("o4");
    expect(chips[1].label).toBe("T4, 1 item, open 40 minutes, late");
  });
});

describe("stripAmounts", () => {
  it("what each order still owes: unbilled + due on open bills, whole rupees without .00", () => {
    const amounts = stripAmounts([
      { order_id: "a", unbilled_total: "724.00", bill_due: "0.00", currency_code: "INR" },
      { order_id: "b", unbilled_total: "30.00", bill_due: "47.50", currency_code: "INR" },
      { order_id: "c", unbilled_total: "0.00", bill_due: "0.00", currency_code: "INR" },
    ]);
    expect(amounts.get("a")).toBe("₹724");
    expect(amounts.get("b")).toBe("₹77.50");
    expect(amounts.has("c")).toBe(false);
    expect(stripAmounts(null).size).toBe(0);
  });

  it("a busy chip shows the amount instead of the item count; joined tables keep 'With T4'", () => {
    const orders = [order("o4", { table: "t-T4", table_label: "T4+T5", created_at: "2026-10-28T10:30:00Z" })];
    const amounts = new Map([["o4", "₹724"]]);
    const chips = stripTables(
      [
        row("T4", "occupied", { current_order_id: "o4", joined_with: ["T5"] }),
        row("T5", "occupied", { current_order_id: "o4", is_linked: true, joined_with: ["T4"] }),
      ],
      orders,
      NOW,
      amounts,
    );
    expect(chips.map((c) => c.sub)).toEqual(["₹724", "With T4"]);
    expect(chips[0].label).toBe("T4, ₹724, open 10 minutes");
    const [take] = stripTakeaways([order("e", { created_at: "2026-10-28T10:35:00Z" })], NOW, new Map([["e", "₹53"]]));
    expect(take.sub).toBe("₹53");
  });
});

describe("stripPrinted", () => {
  it("red chips for orders whose open bill the guest already holds", () => {
    const printed = stripPrinted([
      { order_id: "a", unbilled_total: "0.00", bill_due: "53.00", bill_printed: true, currency_code: "INR" },
      { order_id: "b", unbilled_total: "30.00", bill_due: "0.00", bill_printed: false, currency_code: "INR" },
      { order_id: "c", unbilled_total: "30.00", bill_due: "0.00", currency_code: "INR" },
    ]);
    expect([...printed]).toEqual(["a"]);
    const orders = [order("a", { table: "t-T4", table_label: "T4", created_at: "2026-10-28T10:30:00Z" })];
    const [chip] = stripTables([row("T4", "occupied", { current_order_id: "a" })], orders, NOW, new Map([["a", "₹53"]]), printed);
    expect(chip.printed).toBe(true);
    expect(chip.label).toBe("T4, ₹53, bill printed, not paid, open 10 minutes");
    const [free] = stripTables([row("T1", "free")], [], NOW, new Map(), printed);
    expect(free.printed).toBe(false);
  });
});

describe("BillStrip", () => {
  let mounted: Mounted | null = null;

  beforeEach(() => {
    router.push.mockReset();
    mutateOrQueue.mockReset();
    refreshLiveFloor.mockClear();
    role = "cashier";
    frame = { shopName: "Demo", waitersCanBill: true };
    features = ["billing.pos", "tables.floor"];
    live = {
      key: "k",
      at: NOW,
      orders: [
        order("o2", { table: "t-T2", table_label: "T2" }),
        order("tk", { token_number: 21, token_label: "Token 21" }),
      ],
      floor: [row("T1", "free"), row("T2", "occupied", { current_order_id: "o2" }), row("T3", "reserved")],
      totals: null,
    };
  });

  afterEach(() => {
    mounted?.unmount();
    mounted = null;
  });

  function chips() {
    return [...mounted!.container.querySelectorAll<HTMLElement>(".bill-chip")];
  }

  it("draws Counter, + Takeaway, the takeaways and the tables; marks the bill on the right", () => {
    mounted = mount(BillStrip, { active: "o2", onError: () => {} });
    expect(chips().map((c) => c.querySelector(".bill-chip__code")?.textContent)).toEqual([
      "Counter",
      "+ Takeaway",
      "#21",
      "T1",
      "T2",
      "T3",
    ]);
    const t2 = chips().find((c) => c.textContent?.startsWith("T2"))!;
    expect(t2.getAttribute("aria-current")).toBe("true");
    expect(mounted.container.querySelector("a.bill-strip__all")?.getAttribute("href")).toBe("/pos/floor");
  });

  it("a busy table or a token opens its ticket; reserved goes to the Floor", () => {
    mounted = mount(BillStrip, { active: "counter", onError: () => {} });
    click(chips().find((c) => c.textContent?.startsWith("T2"))!);
    click(chips().find((c) => c.textContent?.startsWith("#21"))!);
    click(chips().find((c) => c.textContent?.startsWith("T3"))!);
    expect(router.push.mock.calls.map((c) => c[0])).toEqual(["/pos/ticket/o2", "/pos/ticket/tk", "/pos/floor"]);
  });

  it("a free table starts an order on it, then opens the ticket", async () => {
    mutateOrQueue.mockResolvedValue({ data: { id: "new1" } });
    mounted = mount(BillStrip, { active: "counter", onError: () => {} });
    click(chips().find((c) => c.textContent?.startsWith("T1"))!);
    await flush();
    await flush();
    expect(mutateOrQueue).toHaveBeenCalledWith(
      expect.objectContaining({ path: "/orders/", method: "POST", body: { table_id: "t-T1" }, table_id: "t-T1" }),
    );
    expect(router.push).toHaveBeenCalledWith("/pos/ticket/new1");
    expect(refreshLiveFloor).toHaveBeenCalledWith(true);
  });

  it("+ Takeaway: Quick bill's own switch when given, else Quick bill in takeaway", () => {
    const onTakeaway = vi.fn();
    mounted = mount(BillStrip, { active: "counter", onTakeaway, onError: () => {} });
    click(chips()[1]);
    expect(onTakeaway).toHaveBeenCalledTimes(1);
    mounted.unmount();
    mounted = mount(BillStrip, { active: "o2", onError: () => {} });
    click(chips()[1]);
    expect(router.push).toHaveBeenCalledWith("/pos/counter?takeaway=1");
  });

  it("a waiter who can't bill gets no Counter chip", () => {
    role = "waiter";
    frame = { shopName: "Demo", waitersCanBill: false };
    mounted = mount(BillStrip, { active: "o2", onError: () => {} });
    expect(chips()[0].textContent).toContain("+ Takeaway");
  });

  it("hides for a shop with no tables and no open takeaway", () => {
    features = ["billing.pos"];
    live = { key: "k", at: NOW, orders: [], floor: null, totals: null };
    mounted = mount(BillStrip, { active: "counter", onError: () => {} });
    expect(mounted.container.innerHTML).toBe("");
  });

  it("shows no table chips and no All tables until Tables is known to be on", () => {
    features = null;
    mounted = mount(BillStrip, { active: "counter", onError: () => {} });
    expect(mounted.container.textContent).not.toContain("T2");
    expect(mounted.container.querySelector(".bill-strip__all")).toBeNull();
  });
});
