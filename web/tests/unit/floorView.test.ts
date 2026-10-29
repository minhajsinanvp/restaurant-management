// POS floor Mine / All switch + My day chip (docs/v2/types/staff-sales.md § UI): lib/pos/floorView.ts.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { formatCurrency } from "@/lib/money";
import {
  FLOOR_VIEW_KEY,
  indexOrders,
  loadFloorView,
  mineFloorRows,
  mineTakeaways,
  myDayText,
  saveFloorView,
  splitActiveOrders,
  takenByUser,
} from "@/lib/pos/floorView";
import type { FloorRow, Order } from "@/lib/pos/types";
import type { StaffRef } from "@/lib/staffRef";

const ME = "u-me";
const ANU: StaffRef = { id: "u-anu", username: "anu", role: "waiter" };
const MINE: StaffRef = { id: ME, username: "me", role: "waiter" };

function order(id: string, table: string | null, takenBy?: StaffRef | null): Order {
  const o: Order = { id, number: id.toUpperCase(), status: "open", table, table_label: table ?? "Takeaway", invoice: null, lines: [{ id: `${id}a`, name_snapshot: "Tea", quantity: "1", unit_price: "10.00", status: "pending", invoice: null }] };
  if (takenBy !== undefined) o.taken_by = takenBy;
  return o;
}

function row(id: string, orderId: string | null = null): FloorRow {
  return {
    table: { id, code: id.toUpperCase(), name: id, display_name: id, capacity: 4, status: orderId ? "occupied" : "free" },
    current_order_id: orderId,
    current_order_number: orderId ? orderId.toUpperCase() : null,
  };
}

beforeEach(() => localStorage.clear());
afterEach(() => localStorage.clear());

describe("floor view preference", () => {
  it("defaults to All and remembers Mine per device", () => {
    expect(loadFloorView()).toBe("all");
    saveFloorView("mine");
    expect(localStorage.getItem(FLOOR_VIEW_KEY)).toBe("mine");
    expect(loadFloorView()).toBe("mine");
    saveFloorView("all");
    expect(loadFloorView()).toBe("all");
  });

  it("ignores junk and survives blocked storage", () => {
    localStorage.setItem(FLOOR_VIEW_KEY, "everyone");
    expect(loadFloorView()).toBe("all");
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    expect(loadFloorView()).toBe("all");
    expect(() => saveFloorView("mine")).not.toThrow();
  });
});

describe("Mine filtering", () => {
  it("splits active orders into takeaways and table orders", () => {
    const { takeaways, tableOrders } = splitActiveOrders([
      order("o1", null),
      order("o2", "t1"),
      order("o3", null),
    ]);
    expect(takeaways.map((o) => o.id)).toEqual(["o1", "o3"]);
    expect(tableOrders.map((o) => o.id)).toEqual(["o2"]);
  });

  it("leaves out a takeaway with no items (quick-bill.md § Leaving an empty bill)", () => {
    const empty = { ...order("o4", null), lines: [] };
    const voided = { ...order("o5", null), lines: [{ ...order("o5", null).lines[0], status: "void" as const }] };
    const { takeaways } = splitActiveOrders([order("o1", null), empty, voided]);
    expect(takeaways.map((o) => o.id)).toEqual(["o1"]);
  });

  it("counts an order as mine only when taken_by is me", () => {
    expect(takenByUser(order("o1", null, MINE), ME)).toBe(true);
    expect(takenByUser(order("o1", null, ANU), ME)).toBe(false);
    expect(takenByUser(order("o1", null, null), ME)).toBe(false); // not recorded
    expect(takenByUser(order("o1", null), ME)).toBe(false); // older API
    expect(takenByUser(order("o1", null, MINE), null)).toBe(false); // no signed-in user id
    expect(takenByUser(undefined, ME)).toBe(false);
  });

  it("keeps only my takeaways", () => {
    const list = [order("a", null, MINE), order("b", null, ANU), order("c", null, null)];
    expect(mineTakeaways(list, ME).map((o) => o.id)).toEqual(["a"]);
  });

  it("keeps my tables (linked too), my offline-queued tables and free tables", () => {
    const orders = indexOrders([order("o-me", "t1", MINE), order("o-anu", "t2", ANU), order("o-old", "t3", null)]);
    const linked: FloorRow = { ...row("t4", "o-me"), is_linked: true, joined_with: ["T1"] };
    const rows = [row("t1", "o-me"), row("t2", "o-anu"), row("t3", "o-old"), linked, row("t5"), row("t6"), row("t7", "o-gone")];
    const pending = new Set(["t6"]);
    expect(mineFloorRows(rows, orders, ME, pending).map((r) => r.table.id)).toEqual(["t1", "t4", "t5", "t6"]);
    // Other waiters' and not-recorded orders, and orders not in the active list, drop out.
    expect(mineFloorRows(rows, orders, ME).map((r) => r.table.id)).toEqual(["t1", "t4", "t5", "t6"]);
    const reserved: FloorRow = { ...row("t8"), table: { ...row("t8").table, status: "reserved" } };
    expect(mineFloorRows([reserved], orders, ME)).toEqual([]);
  });
});

describe("myDayText", () => {
  it("shows orders and sales in the shop currency", () => {
    const base = {
      user: { ...MINE, is_active: true },
      cancelled_orders: 0,
      bills: 2,
      avg_bill: "620.00",
      tips: "0.00",
      collected: { cash: "0.00", upi: "0.00", card: "0.00" },
      collected_total: "0.00",
    };
    expect(myDayText({ currency_code: "INR", row: { ...base, orders: 3, sales_total: "1240.00" } })).toBe(
      `3 orders · ${formatCurrency("1240.00", "INR")}`,
    );
    expect(myDayText({ currency_code: "AED", row: { ...base, orders: 1, sales_total: "0.00" } })).toBe(
      `1 order · ${formatCurrency("0.00", "AED")}`,
    );
  });
});
