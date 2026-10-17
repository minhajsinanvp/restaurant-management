import { describe, expect, it } from "vitest";

import {
  isOrderActive,
  isOrderClosed,
  isOrderMerged,
  mergedIntoId,
  ORDER_CLOSED_STATUSES,
} from "@/lib/orderStatus";
import {
  activeOrderTargets,
  confirmCopy,
  doneMessage,
  floorJoin,
  freeTableTargets,
  MERGE_MAX_SOURCES,
  mergeBody,
  mergeConfirm,
  movableLineIds,
  moveLinesBody,
  moveLinesConfirm,
  moveLinesNavigateTo,
  movesWholeOrder,
  moveTableBody,
  moveTableConfirm,
  orderLinesTotal,
  outboxJobsForOrder,
  pendingSyncMessage,
  orderPlaceLabel,
  primaryTableCode,
  tableMoveRequest,
  type OrderTarget,
  type TableTarget,
} from "@/lib/pos/tableMoves";
import type { FloorRow, Order, OrderLine } from "@/lib/pos/types";
import { diffKitchenQueue, type KitchenOrderLike } from "@/lib/ui/kitchenAlerts";

function row(
  id: string,
  code: string,
  status: FloorRow["table"]["status"],
  extra: Partial<Omit<FloorRow, "table">> = {},
): FloorRow {
  return {
    table: { id, code, name: code, display_name: code, capacity: 4, status },
    current_order_id: null,
    current_order_number: null,
    ...extra,
  };
}

function line(id: string, status = "pending", extra: Partial<OrderLine> = {}): OrderLine {
  return { id, name_snapshot: `Dish ${id}`, quantity: "1", unit_price: "100.00", status, invoice: null, ...extra };
}

function order(id: string, number: string, extra: Partial<Order> = {}): Order {
  return {
    id,
    number,
    status: "in_kitchen",
    table: null,
    table_label: "Takeaway",
    invoice: null,
    lines: [],
    ...extra,
  };
}

const t3 = row("t3", "T3", "occupied", { current_order_id: "o41", current_order_number: "ORD-0041" });
const t4 = row("t4", "T4", "occupied", {
  current_order_id: "o42",
  current_order_number: "ORD-0042",
  joined_with: ["T6"],
});
const t5 = row("t5", "T5", "free");
const t6 = row("t6", "T6", "occupied", {
  current_order_id: "o42",
  current_order_number: "ORD-0042",
  joined_with: ["T4"],
  is_linked: true,
});
const t7 = row("t7", "T7", "reserved");
const t8 = row("t8", "T8", "blocked");
const floor = [t3, t4, t5, t6, t7, t8];

const ord41 = order("o41", "ORD-0041", {
  table: "t3",
  table_label: "T3",
  lines: [line("a", "preparing"), line("b"), line("v", "void")],
});

describe("orderStatus", () => {
  it("treats merged as closed, like billed and cancelled", () => {
    expect(ORDER_CLOSED_STATUSES).toEqual(["billed", "cancelled", "merged"]);
    for (const s of ["billed", "cancelled", "merged"]) {
      expect(isOrderClosed(s)).toBe(true);
      expect(isOrderActive(s)).toBe(false);
    }
    for (const s of ["open", "in_kitchen", "ready", "served"]) {
      expect(isOrderClosed(s)).toBe(false);
      expect(isOrderActive(s)).toBe(true);
    }
    expect(isOrderActive("something_new")).toBe(false);
    expect(isOrderActive(undefined)).toBe(false);
    expect(isOrderMerged("merged")).toBe(true);
  });

  it("reads the merge target from merged_into or merged_into_id", () => {
    expect(mergedIntoId({ merged_into: "o42" })).toBe("o42");
    expect(mergedIntoId({ merged_into_id: "o43" })).toBe("o43");
    expect(mergedIntoId({})).toBeNull();
  });
});

describe("target lists", () => {
  it("free tables: no active order (primary or linked), not blocked, reserved flagged", () => {
    const targets = freeTableTargets(floor, ord41);
    expect(targets.map((t) => t.code)).toEqual(["T5", "T7"]);
    expect(targets.find((t) => t.code === "T7")?.reserved).toBe(true);
    expect(targets.find((t) => t.code === "T5")?.reserved).toBe(false);
  });

  it("free tables never include the order's own primary or linked tables (stale floor)", () => {
    const stale = [row("t3", "T3", "free"), row("t9", "T9", "free"), t5];
    const joined = { ...ord41, linked_tables: [{ id: "t9", code: "T9" }] };
    expect(freeTableTargets(stale, joined).map((t) => t.code)).toEqual(["T5"]);
  });

  it("free tables tolerate an older floor API without joined_with / is_linked", () => {
    const old = [row("t1", "T1", "free"), row("t2", "T2", "occupied", { current_order_id: "x" })];
    expect(freeTableTargets(old, ord41).map((t) => t.code)).toEqual(["T1"]);
  });

  it("active orders: never the current or a closed one; dine-in by label, then takeaway", () => {
    const orders = [
      order("tk", "ORD-0050", { lines: [line("x")] }),
      order("o10", "ORD-0045", { table: "t10", table_label: "T10" }),
      order("o42", "ORD-0042", {
        table: "t4",
        table_label: "T4+T6",
        lines: [line("c", "preparing", { unit_price: "0.10" }), line("d", "ready", { unit_price: "0.20" }), line("e", "void")],
      }),
      ord41,
      order("m", "ORD-0039", { status: "merged", table: "t2", table_label: "T2" }),
      order("b", "ORD-0038", { status: "billed", table: "t2", table_label: "T2" }),
    ];
    const targets = activeOrderTargets(orders, ord41);
    expect(targets.map((t) => t.number)).toEqual(["ORD-0042", "ORD-0045", "ORD-0050"]);
    const o42 = targets[0];
    expect(o42).toMatchObject({ label: "T4+T6", takeaway: false, itemCount: 2, total: "0.30" });
    expect(targets[2]).toMatchObject({ label: "Takeaway", takeaway: true });
  });

  it("order total is exact and skips void lines", () => {
    const o = order("x", "X", {
      lines: [
        line("1", "pending", { quantity: "3", unit_price: "19.99" }),
        line("2", "void", { quantity: "1", unit_price: "500" }),
        line("3", "served", { quantity: "1.000", unit_price: "0.01" }),
      ],
    });
    expect(orderLinesTotal(o)).toBe("59.98");
  });
});

describe("labels", () => {
  it("place label and primary table code", () => {
    expect(orderPlaceLabel({ table: null, table_label: "" })).toBe("Takeaway");
    expect(orderPlaceLabel({ table: "t4", table_label: "T4+T3" })).toBe("T4+T3");
    expect(primaryTableCode({ table: "t4", table_label: "T4+T6" }, floor)).toBe("T4");
    expect(primaryTableCode({ table: "gone", table_label: "T4+T6" }, [])).toBe("T4");
    expect(primaryTableCode({ table: null, table_label: "Takeaway" })).toBe("Takeaway");
  });

  it("floor tile copy for joined tables only", () => {
    expect(floorJoin(t4)).toEqual({ order: "Joined · ORD-0042", withTables: "with T6" });
    expect(floorJoin(t6)).toEqual({ order: "Joined · ORD-0042", withTables: "with T4" });
    expect(floorJoin(row("a", "A1", "occupied", { current_order_id: "o", joined_with: ["B1", "C1"] }))).toEqual({
      order: "Joined",
      withTables: "with B1 and C1",
    });
    expect(floorJoin(t3)).toBeNull();
    expect(floorJoin(t5)).toBeNull();
  });
});

const T5: TableTarget = { kind: "table", id: "t5", code: "T5", name: "T5", capacity: 4, reserved: false };
const T7: TableTarget = { ...T5, id: "t7", code: "T7", reserved: true };
const O42: OrderTarget = {
  kind: "order",
  id: "o42",
  number: "ORD-0042",
  label: "T4",
  takeaway: false,
  total: "300.00",
  itemCount: 3,
};

describe("confirm wording", () => {
  it("shift names the order, from and to", () => {
    const c = moveTableConfirm(ord41, T5, floor);
    expect(c.title).toBe("Move ORD-0041 from T3 to T5?");
    expect(c.confirmLabel).toBe("Move to T5");
    expect(c.details.join(" ")).toContain("keep cooking");
  });

  it("shift of a joined order keeps its linked tables; reserved target is flagged", () => {
    const joined = { ...ord41, table_label: "T3+T9", linked_tables: [{ id: "t9", code: "T9" }] };
    const c = moveTableConfirm(joined, T7, floor);
    expect(c.title).toBe("Move ORD-0041 from T3 to T7?");
    expect(c.details).toContain("T9 stays joined to this ticket.");
    expect(c.details.join(" ")).toContain("T7 is reserved");
  });

  it("shift of a takeaway order", () => {
    const tk = order("tk", "ORD-0050");
    expect(moveTableConfirm(tk, T5).title).toBe("Move ORD-0050 from Takeaway to T5?");
  });

  it("merge names the source and its table", () => {
    const c = mergeConfirm(ord41, [O42]);
    expect(c.title).toBe("Merge ORD-0042 (T4) into this ticket?");
    expect(c.details).toContain("Its 3 items move to ORD-0041.");
    expect(c.details).toContain("T4 joins this ticket and stays occupied.");
    expect(mergeConfirm(ord41, [{ ...O42, itemCount: 1 }]).details).toContain("Its 1 item moves to ORD-0041.");
    const two = mergeConfirm(ord41, [O42, { ...O42, id: "tk", number: "ORD-0050", label: "Takeaway", takeaway: true }]);
    expect(two.title).toBe("Merge 2 tickets (T4, Takeaway) into this ticket?");
  });

  it("move lines counts items and names the target", () => {
    expect(moveLinesConfirm(ord41, ["a", "b"], T5, floor).title).toBe("Move 2 items to T5?");
    const one = moveLinesConfirm(ord41, ["b"], O42, floor);
    expect(one.title).toBe("Move 1 item to ORD-0042 (T4)?");
    expect(one.confirmLabel).toBe("Move 1 item");
  });

  it("move lines warns when every item leaves (source closes, table freed)", () => {
    const all = moveLinesConfirm(ord41, ["a", "b"], O42, floor);
    expect(all.details.join(" ")).toContain("ORD-0041 closes and T3 is freed");
    const some = moveLinesConfirm(ord41, ["b"], T5, floor);
    expect(some.details.join(" ")).not.toContain("closes");
    expect(some.details).toContain("A new ticket opens on T5.");
  });

  it("confirmCopy dispatches on the action", () => {
    expect(confirmCopy(ord41, { kind: "move_table", table: T5 }, floor).title).toBe("Move ORD-0041 from T3 to T5?");
    expect(confirmCopy(ord41, { kind: "merge", sources: [O42] }).title).toBe("Merge ORD-0042 (T4) into this ticket?");
    expect(confirmCopy(ord41, { kind: "move_lines", lineIds: ["a", "b"], target: T5 }).title).toBe(
      "Move 2 items to T5?",
    );
  });
});

describe("lines", () => {
  it("only unbilled, non-void lines are movable", () => {
    const o = order("x", "X", {
      lines: [line("a"), line("b", "served", { invoice: "inv1" }), line("v", "void")],
    });
    expect(movableLineIds(o, ["v", "b", "a", "zz"])).toEqual(["a"]);
  });

  it("whole-order move counts billed lines as staying", () => {
    const o = order("x", "X", { lines: [line("a"), line("b", "served", { invoice: "inv1" }), line("v", "void")] });
    expect(movesWholeOrder(o, ["a"])).toBe(false);
    expect(movesWholeOrder(ord41, ["a", "b"])).toBe(true);
    expect(movesWholeOrder(order("e", "E"), [])).toBe(false);
  });
});

describe("offline outbox guard", () => {
  it("finds queued jobs for this ticket (own path, scope, or one of its line paths)", () => {
    const jobs = [
      { path: "/orders/o41/send-kitchen/", scope: null },
      { path: "/orders/lines/zz/quantity/", scope: ["o41"] },
      { path: "/orders/lines/a/void/" },
      { path: "/orders/o42/lines/", scope: null },
      { path: "/billing/invoices/i1/payments/", scope: null },
    ];
    expect(outboxJobsForOrder(jobs, ord41).map((j) => j.path)).toEqual([
      "/orders/o41/send-kitchen/",
      "/orders/lines/zz/quantity/",
      "/orders/lines/a/void/",
    ]);
    expect(pendingSyncMessage(1)).toMatch(/^1 offline change on this ticket hasn't synced yet/);
    expect(pendingSyncMessage(3)).toMatch(/^3 offline changes on this ticket haven't synced yet/);
  });
});

describe("request bodies", () => {
  it("shift", () => {
    expect(moveTableBody("t5")).toEqual({ table_id: "t5" });
    expect(() => moveTableBody("")).toThrow();
  });

  it("merge: distinct sources, never the target, 1–5", () => {
    expect(mergeBody("o41", ["o42", "o42", "o41", "o43"])).toEqual({ order_ids: ["o42", "o43"] });
    expect(() => mergeBody("o41", ["o41"])).toThrow("Pick a ticket to merge");
    const six = Array.from({ length: MERGE_MAX_SOURCES + 1 }, (_, i) => `s${i}`);
    expect(() => mergeBody("o41", six)).toThrow("at most 5");
  });

  it("move lines: exactly one of to_order_id / to_table_id", () => {
    expect(moveLinesBody(["a", "b", "a"], O42)).toEqual({ line_ids: ["a", "b"], to_order_id: "o42" });
    const toTable = moveLinesBody(["a"], T5);
    expect(toTable).toEqual({ line_ids: ["a"], to_table_id: "t5" });
    expect("to_order_id" in toTable).toBe(false);
    expect(() => moveLinesBody([], T5)).toThrow("Tick the items to move");
  });

  it("paths per endpoint", () => {
    expect(tableMoveRequest("o41", { kind: "move_table", table: T5 })).toEqual({
      kind: "move_table",
      path: "/orders/o41/move-table/",
      body: { table_id: "t5" },
    });
    expect(tableMoveRequest("o41", { kind: "merge", sources: [O42] })).toEqual({
      kind: "merge",
      path: "/orders/o41/merge/",
      body: { order_ids: ["o42"] },
    });
    expect(tableMoveRequest("o41", { kind: "move_lines", lineIds: ["b"], target: O42 })).toEqual({
      kind: "move_lines",
      path: "/orders/o41/move-lines/",
      body: { line_ids: ["b"], to_order_id: "o42" },
    });
  });
});

describe("outcome", () => {
  it("navigates to the target only when the source was emptied", () => {
    const to = order("o42", "ORD-0042", { status: "in_kitchen" });
    expect(moveLinesNavigateTo({ from_order: { ...ord41, status: "merged" }, to_order: to })).toBe(
      "/pos/ticket/o42",
    );
    expect(moveLinesNavigateTo({ from_order: ord41, to_order: to })).toBeNull();
  });

  it("done messages", () => {
    const moved = { ...ord41, table: "t5", table_label: "T5" };
    expect(doneMessage({ kind: "move_table", table: T5 }, moved)).toBe("Moved ORD-0041 to T5");
    expect(doneMessage({ kind: "merge", sources: [O42] }, ord41)).toBe("Merged ORD-0042 into this ticket");
    const res = { from_order: ord41, to_order: order("n", "ORD-0060", { table: "t5", table_label: "T5" }) };
    expect(doneMessage({ kind: "move_lines", lineIds: ["b"], target: T5 }, res)).toBe("Moved 1 item to T5 (ORD-0060)");
    expect(doneMessage({ kind: "move_lines", lineIds: ["a", "b"], target: O42 }, res)).toBe(
      "Moved 2 items to ORD-0042",
    );
  });
});

describe("KDS alerts after a move", () => {
  const k = (id: string, lines: [string, string][]): KitchenOrderLike => ({
    id,
    lines: lines.map(([lid, status]) => ({ id: lid, status })),
  });

  it("moved lines on a ticket new to the board don't chime as a new KOT", () => {
    const s0 = diffKitchenQueue(null, [k("o41", [["a", "preparing"]])]).seen;
    // Move items: `a` now sits on a fresh order o60.
    const d1 = diffKitchenQueue(s0, [k("o60", [["a", "preparing"]])]);
    expect(d1.newTickets).toEqual([]);
    expect(d1.addonLines).toEqual([]);
    // A genuinely new fired line on it later is an add-on, as usual.
    const d2 = diffKitchenQueue(d1.seen, [k("o60", [["a", "preparing"], ["n", "preparing"]])]);
    expect(d2.addonLines).toEqual(["n"]);
  });

  it("merge into a ticket already on the board adds no add-on alert", () => {
    const s0 = diffKitchenQueue(null, [k("o41", [["a", "preparing"]]), k("o42", [["c", "ready"]])]).seen;
    const d1 = diffKitchenQueue(s0, [k("o42", [["c", "ready"], ["a", "preparing"]])]);
    expect(d1.newTickets).toEqual([]);
    expect(d1.addonLines).toEqual([]);
  });
});
