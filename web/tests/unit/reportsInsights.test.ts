import { describe, expect, it } from "vitest";

import { activeHours, hourLabel, percentChange } from "@/lib/admin/dayReport";
import { profitRowName, sortProfitRows, type ItemProfitRow } from "@/lib/admin/itemProfit";

describe("report comparisons", () => {
  it("percent change, none when the earlier period was zero", () => {
    expect(percentChange("1100", "1000")).toBe(10);
    expect(percentChange(900, 1000)).toBe(-10);
    expect(percentChange("333", "1000")).toBe(-66.7);
    expect(percentChange(50, 0)).toBeNull();
  });

  it("hour labels and the busy part of the day", () => {
    expect(hourLabel(0)).toBe("12 am");
    expect(hourLabel(9)).toBe("9 am");
    expect(hourLabel(12)).toBe("12 pm");
    expect(hourLabel(23)).toBe("11 pm");
    const rows = Array.from({ length: 24 }, (_, h) => ({ hour: h, bills: h >= 11 && h <= 22 && h !== 15 ? 2 : 0, sales: "0" }));
    const shown = activeHours(rows);
    expect(shown[0].hour).toBe(11);
    expect(shown[shown.length - 1].hour).toBe(22);
    expect(shown).toHaveLength(12); // 3 pm stays, with 0 bills
    expect(activeHours(rows.map((r) => ({ ...r, bills: 0 })))).toHaveLength(24);
  });
});

describe("profit per item", () => {
  const row = (over: Partial<ItemProfitRow>): ItemProfitRow => ({
    menu_item_id: "m",
    variant_id: null,
    name: "Item",
    variant_name: "",
    quantity: "1",
    revenue: "100",
    unit_cost: "40",
    cost: "40",
    profit: "60",
    margin_pct: "60.0",
    cost_status: "ok",
    missing_costs: [],
    ...over,
  });

  it("uncostable rows go last when sorting by profit or margin", () => {
    const rows = [
      row({ name: "A", profit: "10", margin_pct: "50.0" }),
      row({ name: "B", profit: null, margin_pct: null, cost_status: "no_recipe", revenue: "900" }),
      row({ name: "C", profit: "80", margin_pct: "20.0" }),
    ];
    expect(sortProfitRows(rows, "profit").map((r) => r.name)).toEqual(["C", "A", "B"]);
    expect(sortProfitRows(rows, "margin").map((r) => r.name)).toEqual(["A", "C", "B"]);
    expect(sortProfitRows(rows, "revenue").map((r) => r.name)).toEqual(["B", "A", "C"]);
  });

  it("names a size", () => {
    expect(profitRowName({ name: "Alfaham", variant_name: "Quarter" })).toBe("Alfaham · Quarter");
    expect(profitRowName({ name: "Khubus", variant_name: "" })).toBe("Khubus");
  });
});
