import { describe, expect, it } from "vitest";

import { cancelItemsBody, cutRows, cutText, cutValue, setCut, type Cuts } from "@/lib/pos/cancelItems";
import type { Order } from "@/lib/pos/types";

type Line = Order["lines"][number];
const line = (over: Partial<Line>): Line =>
  ({ id: "a", name_snapshot: "Chicken Curry", quantity: "3", unit_price: "140.00", status: "preparing", invoice: null, ...over }) as Line;

describe("cancel several dishes together", () => {
  it("counts up to the row's quantity and back to nothing", () => {
    let cuts: Cuts = {};
    for (let i = 1; i <= 5; i += 1) cuts = setCut(cuts, line({}), (cuts.a?.count ?? 0) + 1);
    expect(cuts).toEqual({ a: { count: 3, of: "3" } });
    expect(setCut(cuts, line({}), 0)).toEqual({});
  });
  it("collects several dishes into one request", () => {
    const rows = cutRows([line({}), line({ id: "b", name_snapshot: "Tea", quantity: "2", unit_price: "15.00" })], {
      a: { count: 2, of: "3" },
      b: { count: 1, of: "2" },
    });
    expect(cutText(rows)).toBe("2 × Chicken Curry, 1 × Tea");
    expect(cutValue(rows)).toBe("295.00");
    expect(cancelItemsBody(rows, " Wrong item ")).toEqual({
      lines: [
        { line_id: "a", quantity: "2", of: "3" },
        { line_id: "b", quantity: "1", of: "2" },
      ],
      reason: "Wrong item",
    });
  });
  it("drops rows that were billed, voided or never sent", () => {
    const lines = [line({ invoice: "inv" }), line({ id: "b", status: "void" }), line({ id: "c", status: "pending" })];
    const one = { count: 1, of: "3" };
    expect(cutRows(lines, { a: one, b: one, c: one })).toEqual([]);
  });
  it("never sends a mark again once the quantity changed (reply lost, or another till)", () => {
    const cuts = setCut({}, line({}), 1);
    expect(cutRows([line({ quantity: "3.000" })], cuts)).toHaveLength(1);
    expect(cutRows([line({ quantity: "2" })], cuts)).toEqual([]);
  });
  it("keeps weights and their value as the server rounds them", () => {
    const weighed = line({ quantity: "2.3", unit_price: "33.33" });
    const rows = cutRows([weighed], setCut({}, weighed, 2.3 - 1));
    expect(cancelItemsBody(rows, "Wrong item").lines[0].quantity).toBe("1.3");
    expect(cutValue(rows)).toBe("43.33");
  });
});
