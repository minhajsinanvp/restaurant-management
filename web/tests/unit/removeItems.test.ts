import { describe, expect, it } from "vitest";

import {
  billDiscount,
  billRowToLine,
  keptQty,
  remainingLines,
  removedCount,
  removedValue,
  removeNeedsPin,
  removeRows,
  stepKeep,
  wouldEmptyBill,
  type BillRow,
} from "@/lib/pos/removeItems";

function row(id: string, quantity: string, unit_price: string, extra: Partial<BillRow> = {}): BillRow {
  return {
    id,
    menu_item: `item-${id}`,
    variant: null,
    name_snapshot: `Item ${id}`,
    quantity,
    unit_price,
    tax_rate: "5.00",
    packing_unit_charge: "0.00",
    modifiers: [],
    ...extra,
  };
}

const tea = billRowToLine(row("tea", "3.000", "12.00"));
const puff = billRowToLine(row("puff", "1.000", "25.00", { tax_rate: "18.00", packing_unit_charge: "5.00" }));
const rice = billRowToLine(row("rice", "1.500", "33.33"));

describe("billRowToLine", () => {
  it("keeps the bill row id and reads the API's decimals", () => {
    expect(tea).toMatchObject({ key: "bill:tea", invoiceLineId: "tea", qty: 3, unit_price: "12.00", tax_rate: "5.00" });
    expect(puff.packing_unit).toBe("5.00");
    expect(rice.qty).toBe(1.5);
  });

  it("names the options", () => {
    const line = billRowToLine(
      row("dosa", "1", "60.00", { modifiers: [{ group: "Extras", name: "Ghee", price: "10.00" }] }),
    );
    expect(line.modifier_names).toEqual(["Ghee"]);
  });
});

describe("stepKeep", () => {
  it("steps whole numbers between 0 and the bill quantity", () => {
    expect(stepKeep(3, 3, -1)).toBe(2);
    expect(stepKeep(1, 3, -1)).toBe(0);
    expect(stepKeep(0, 3, -1)).toBe(0);
    expect(stepKeep(2, 3, 1)).toBe(3);
    expect(stepKeep(3, 3, 1)).toBe(3);
  });

  it("goes through whole numbers from a fraction and back up to it", () => {
    expect(stepKeep(1.5, 1.5, -1)).toBe(1);
    expect(stepKeep(1, 1.5, -1)).toBe(0);
    expect(stepKeep(0, 1.5, 1)).toBe(1);
    expect(stepKeep(1, 1.5, 1)).toBe(1.5);
  });
});

describe("removal plan", () => {
  const lines = [tea, puff, rice];

  it("untouched rows keep everything and send nothing", () => {
    expect(keptQty(tea, {})).toBe(3);
    expect(removeRows(lines, {})).toEqual([]);
    expect(removedCount(lines, {})).toBe(0);
    expect(removedValue(lines, {})).toBe("0.00");
    expect(wouldEmptyBill(lines, {})).toBe(false);
  });

  it("sends the quantity taken off per row", () => {
    const keep = { tea: 2, puff: 0 };
    expect(removeRows(lines, keep)).toEqual([
      { invoice_line_id: "tea", quantity: "1" },
      { invoice_line_id: "puff", quantity: "1" },
    ]);
    expect(removedCount(lines, keep)).toBe(2);
    expect(removedValue(lines, keep)).toBe("37.00");
  });

  it("removed value rounds each row half-up like the server", () => {
    // 1.5 × 33.33 = 49.995 → 50.00; 0.5 × 33.33 = 16.665 → 16.67.
    expect(removedValue([rice], { rice: 0 })).toBe("50.00");
    expect(removedValue([rice], { rice: 1 })).toBe("16.67");
    expect(removeRows([rice], { rice: 1 })).toEqual([{ invoice_line_id: "rice", quantity: "0.5" }]);
  });

  it("clamps a kept quantity to the bill", () => {
    expect(keptQty(tea, { tea: 9 })).toBe(3);
    expect(keptQty(tea, { tea: -1 })).toBe(0);
  });

  it("every row at 0 would empty the bill", () => {
    expect(wouldEmptyBill(lines, { tea: 0, puff: 0, rice: 0 })).toBe(true);
    expect(wouldEmptyBill(lines, { tea: 0, puff: 0 })).toBe(false);
    expect(wouldEmptyBill([], {})).toBe(false);
  });

  it("what stays, as cart lines", () => {
    const stay = remainingLines(lines, { tea: 1, puff: 0 });
    expect(stay.map((l) => [l.key, l.qty])).toEqual([
      ["bill:tea", 1],
      ["bill:rice", 1.5],
    ]);
    expect(stay[0]).not.toHaveProperty("invoiceLineId");
  });
});

describe("removeNeedsPin", () => {
  it("managers never; others unless the shop turned it off", () => {
    expect(removeNeedsPin(true, null)).toBe(false);
    expect(removeNeedsPin(false, null)).toBe(true);
    expect(removeNeedsPin(false, { manager_pin_required: true, manager_pin_skip: [] })).toBe(true);
    expect(removeNeedsPin(false, { manager_pin_required: false })).toBe(false);
    expect(removeNeedsPin(false, { manager_pin_skip: ["remove_bill_items"] })).toBe(false);
    expect(removeNeedsPin(false, { manager_pin_skip: ["reprint"] })).toBe(true);
  });
});

describe("billDiscount", () => {
  it("reads a percent or fixed bill discount; none / zero is null", () => {
    expect(billDiscount({ discount_type: "percent", discount_value: "10.00", discount_reason: "Regular" })).toEqual({
      type: "percent",
      value: "10.00",
      reason: "Regular",
    });
    expect(billDiscount({ discount_type: "fixed", discount_value: "50", discount_reason: "" })?.type).toBe("fixed");
    expect(billDiscount({ discount_type: "none", discount_value: "0" })).toBeNull();
    expect(billDiscount({ discount_type: "percent", discount_value: "0.00" })).toBeNull();
    expect(billDiscount({})).toBeNull();
  });
});
