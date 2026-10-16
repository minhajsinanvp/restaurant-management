import { describe, expect, it } from "vitest";

import { diffKitchenQueue, type KitchenOrderLike } from "@/lib/ui/kitchenAlerts";
import { bumpLabel, nextKdsStatus, recallKdsStatus } from "@/lib/ui/kdsFlow";

const order = (id: string, lines: [string, string][]): KitchenOrderLike => ({
  id,
  lines: lines.map(([lid, status]) => ({ id: lid, status })),
});

describe("diffKitchenQueue", () => {
  it("first load seeds silently (no alert storm)", () => {
    const d = diffKitchenQueue(null, [order("o1", [["a", "preparing"]]), order("o2", [["b", "ready"]])]);
    expect(d.newTickets).toEqual([]);
    expect(d.addonLines).toEqual([]);
    expect([...d.seen.orders].sort()).toEqual(["o1", "o2"]);
  });

  it("flags a new ticket once, then stays quiet", () => {
    const s0 = diffKitchenQueue(null, [order("o1", [["a", "preparing"]])]).seen;
    const d1 = diffKitchenQueue(s0, [order("o1", [["a", "preparing"]]), order("o2", [["b", "preparing"]])]);
    expect(d1.newTickets).toEqual(["o2"]);
    expect(d1.addonLines).toEqual([]);
    const d2 = diffKitchenQueue(d1.seen, [order("o1", [["a", "ready"]]), order("o2", [["b", "preparing"]])]);
    expect(d2.newTickets).toEqual([]);
    expect(d2.addonLines).toEqual([]);
  });

  it("flags ADD-ON lines fired on a ticket already on the board", () => {
    const s0 = diffKitchenQueue(null, [order("o1", [["a", "preparing"], ["c", "pending"]])]).seen;
    // `c` was added but not fired: nothing yet.
    const d1 = diffKitchenQueue(s0, [order("o1", [["a", "preparing"], ["c", "pending"]])]);
    expect(d1.addonLines).toEqual([]);
    // Fire new → `c` preparing + brand new `d`.
    const d2 = diffKitchenQueue(d1.seen, [order("o1", [["a", "ready"], ["c", "preparing"], ["d", "preparing"]])]);
    expect(d2.newTickets).toEqual([]);
    expect(d2.addonLines.sort()).toEqual(["c", "d"]);
  });

  it("an order with only unfired lines is not a ticket yet", () => {
    const s0 = diffKitchenQueue(null, []).seen;
    const d1 = diffKitchenQueue(s0, [order("o1", [["a", "pending"]])]);
    expect(d1.newTickets).toEqual([]);
    const d2 = diffKitchenQueue(d1.seen, [order("o1", [["a", "preparing"]])]);
    expect(d2.newTickets).toEqual(["o1"]);
    expect(d2.addonLines).toEqual([]);
  });

  it("served lines don't re-alert and finished tickets are forgotten", () => {
    const s0 = diffKitchenQueue(null, [order("o1", [["a", "ready"], ["b", "preparing"]])]).seen;
    const d1 = diffKitchenQueue(s0, [order("o1", [["a", "served"], ["b", "preparing"]])]);
    expect(d1.addonLines).toEqual([]);
    expect(d1.seen.lines.has("a")).toBe(true);
    const d2 = diffKitchenQueue(d1.seen, []);
    expect(d2.seen.orders.size).toBe(0);
    expect(d2.seen.lines.size).toBe(0);
  });
});

describe("kdsFlow (forward-only)", () => {
  it("bumps only forward and never offers a bump on unfired lines", () => {
    expect(nextKdsStatus("preparing")).toBe("ready");
    expect(nextKdsStatus("ready")).toBe("served");
    expect(nextKdsStatus("served")).toBeNull();
    expect(nextKdsStatus("pending")).toBeNull();
    expect(nextKdsStatus("void")).toBeNull();
    expect(bumpLabel("preparing")).toBe("Mark ready");
  });

  it("manager recall is one step back and never to pending", () => {
    expect(recallKdsStatus("served")).toBe("ready");
    expect(recallKdsStatus("ready")).toBe("preparing");
    expect(recallKdsStatus("preparing")).toBeNull();
    expect(recallKdsStatus("pending")).toBeNull();
  });
});
