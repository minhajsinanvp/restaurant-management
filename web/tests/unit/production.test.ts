import { describe, expect, it } from "vitest";

import {
  costPct,
  draftRows,
  emptyRow,
  plateCost,
  type ProductionLine,
  rowsError,
  saveLines,
  stockInfoMap,
  usableCost,
} from "@/lib/admin/production";
import type { StockItem } from "@/lib/admin/types";

function stock(id: string, name: string, cost: string | null, usable = "100"): StockItem {
  return {
    id,
    name,
    sku: id,
    unit: "kg",
    qty_on_hand: "0",
    reorder_level: "0",
    cost_per_unit: cost,
    usable_pct: usable,
    currency_code: "INR",
    is_active: true,
    is_low_stock: false,
  };
}

const rice = stock("rice", "Rice", "80");
const chicken = stock("chicken", "Chicken", "240", "75");
const salt = stock("salt", "Salt", null);
const info = stockInfoMap([rice, chicken, salt]);

function row(stockItemId: string, normal: string, low = "", high = "") {
  return { ...emptyRow(stockItemId), normal, low, high };
}

describe("usableCost", () => {
  it("divides by the usable part", () => {
    expect(usableCost("40", "85")).toBeCloseTo(47.0588, 3);
    expect(usableCost("240", "75")).toBe(320);
    expect(usableCost("80", "100")).toBe(80);
  });
  it("is null without a unit cost", () => {
    expect(usableCost(null, "85")).toBeNull();
    expect(usableCost("", "85")).toBeNull();
  });
});

describe("plateCost (same rules as the server)", () => {
  const rows = [row("rice", "0.2", "0.19", "0.23"), row("chicken", "0.15")];

  it("main recipe × share + other cost × share", () => {
    // Half (× 0.5): rice 0.2×80×0.5 = 8, chicken 0.15×320×0.5 = 24, other 8×0.5 = 4 → 36.
    expect(plateCost(rows, info, 0.5, 8, 0.5)).toMatchObject({ normal: 36, missing: [], rows: 2 });
  });

  it("gives the range from lowest / highest, blank = normal", () => {
    const c = plateCost(rows, info, 1, 0, 1);
    expect(c.min).toBe(63.2); // 0.19×80 + 0.15×320
    expect(c.normal).toBe(64);
    expect(c.max).toBe(66.4); // 0.23×80 + 0.15×320
  });

  it("names stock with no unit cost and skips half-typed rows", () => {
    const c = plateCost([row("salt", "0.005"), row("rice", ""), emptyRow("")], info, 1, 0, 1);
    expect(c.missing).toEqual(["Salt"]);
    expect(c.rows).toBe(1);
  });
});

describe("costPct", () => {
  it("rounds to one place", () => {
    expect(costPct(62.4, "180")).toBe(34.7);
    expect(costPct(10, null)).toBeNull();
  });
});

describe("rowsError", () => {
  it("accepts a good set", () => {
    expect(rowsError([row("rice", "0.2", "0.19", "0.23")], info, "Main recipe")).toBeNull();
  });
  it("explains each problem in plain words", () => {
    expect(rowsError([emptyRow("")], info, "Full")).toMatch(/choose an ingredient/);
    expect(rowsError([row("rice", "0.2"), row("rice", "0.1")], info, "Full")).toMatch(/Rice is in the recipe twice/);
    expect(rowsError([row("rice", "")], info, "Full")).toMatch(/normal amount of Rice/);
    expect(rowsError([row("rice", "0.2", "0.3")], info, "Full")).toMatch(/lowest ≤ normal ≤ highest/);
    expect(rowsError([row("rice", "0.2", "abc")], info, "Full")).toMatch(/not a number/);
  });
});

describe("saveLines / draftRows round trip", () => {
  it("sends blanks as null and reads equal ends back as blank", () => {
    expect(saveLines("v1", [row("rice", "0.2", "", "0.23")])).toEqual([
      { variant_id: "v1", stock_item_id: "rice", qty_min: null, qty_normal: "0.2", qty_max: "0.23" },
    ]);
    const line: ProductionLine = {
      id: "l1",
      variant_id: null,
      stock_item_id: "rice",
      stock_item_name: "Rice",
      unit: "kg",
      cost_per_unit: "80",
      usable_pct: "100.00",
      usable_cost: "80.00",
      is_active: true,
      qty_min: "0.200",
      qty_normal: "0.200",
      qty_max: "0.230",
    };
    const [d] = draftRows([line, { ...line, id: "l2", variant_id: "v1" }], null);
    expect(d).toMatchObject({ stockItemId: "rice", low: "", normal: "0.2", high: "0.23" });
    expect(draftRows([line], "v1")).toEqual([]);
  });
});
