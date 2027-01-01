import { describe, expect, it } from "vitest";

import { failedSlips, kitchenSlips, slipItems, slipLabel, slipPlace, slipKey, slipsToShow } from "@/lib/pos/kitchenSlips";
import { kotGapText, type PrintJobRow } from "@/lib/printing";

const job = (over: Partial<PrintJobRow> = {}): PrintJobRow =>
  ({
    id: "j1", kind: "kot", status: "failed", order: "o1", station_name: "Kitchen 1", error_message: "Paper out",
    queued_at: "2027-01-01T10:00:00Z", created_at: "2027-01-01T10:00:00Z",
    payload: { table_label: "T3", kot_type: "new", kot_seq: 2, lines: [{ name: "Biriyani", quantity: "2" }, { name: "Tea", quantity: "1" }] },
    ...over,
  }) as PrintJobRow;

describe("kitchen slips", () => {
  it("says where, which slip and what", () => {
    expect([slipPlace(job()), slipLabel(job()), slipItems(job())]).toEqual(["Table T3", "KOT 2 · Kitchen 1", "2 × Biriyani, 1 × Tea"]);
    expect(slipPlace(job({ payload: { table_label: "Takeaway", token_number: 5 } }))).toBe("Token 5");
    expect(slipPlace(job({ payload: {} }))).toBe("Takeaway");
    expect(slipItems(job({ payload: { kot_type: "cancel", lines: [{ name: "Tea", quantity: "1" }] } }))).toBe("Cancel 1 × Tea");
    expect(slipLabel(job({ kind: "kot_move" }))).toBe("Table move · Kitchen 1");
  });
  it("reads an older server's answer as nothing failed", () => {
    expect(failedSlips({})).toEqual([]);
    expect(failedSlips({ failed_slips: [job()] })).toHaveLength(1);
  });
  it("a slip put away stays away until it is tried and fails again", () => {
    const told = new Set([slipKey(job())]);
    expect(slipsToShow([job()], told)).toEqual([]);
    expect(slipsToShow([job({ queued_at: "2027-01-01T10:05:00Z" })], told)).toHaveLength(1);
  });
  it("lists this order's kitchen slips, newest first, no bills", () => {
    const rows = [job(), job({ id: "j2", created_at: "2027-01-01T10:09:00Z" }), job({ id: "b", kind: "bill" }), job({ id: "x", order: "o2" }), job({ id: "c", status: "cancelled" })];
    expect(kitchenSlips(rows, "o1").map((j) => j.id)).toEqual(["j2", "j1"]);
  });
  it("warns about a kitchen without a printer", () => {
    expect(kotGapText({ section: "Juice", prints_on: "Kitchen" })).toContain("print on Kitchen");
    expect(kotGapText({ section: "Main kitchen", prints_on: "" })).toContain("no kitchen slip");
  });
});
