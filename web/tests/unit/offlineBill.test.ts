import { describe, expect, it } from "vitest";

import { offlineBillTotals } from "@/lib/pos/offlineBill";
import type { QuickTaxContext } from "@/lib/pos/quickBill";
import type { OrderLine } from "@/lib/pos/types";

const line = (over: Partial<OrderLine>): OrderLine =>
  ({ id: "l1", menu_item: "m1", name_snapshot: "Biriyani", quantity: "2", unit_price: "200.00", status: "preparing", ...over }) as OrderLine;
const menu = [
  { id: "m1", tax_rate: "5.00", packing_charge: "10.00" },
  { id: "m2", tax_rate: "18.00", packing_charge: "0.00" },
];
const ctx = (over: Partial<QuickTaxContext> = {}): QuickTaxContext => ({ currency_code: "INR", tax_enabled: true, tax_regime: "regular", ...over });
const dineIn = { parcel: false };

describe("offlineBillTotals", () => {
  it("prices that include GST: ₹400 stays ₹400 (was ₹420)", () => {
    const t = offlineBillTotals([line({})], menu, ctx({ prices_include_tax: true }), dineIn);
    expect(t).toMatchObject({ subtotal: "400.00", total: "400.00", tax_amount: "19.04", taxable_value: "380.96" });
  });
  it("tax off, composition and unregistered shops add nothing", () => {
    for (const c of [ctx({ tax_enabled: false }), ctx({ tax_regime: "composition" }), ctx({ tax_regime: "unregistered" })]) {
      expect(offlineBillTotals([line({})], menu, c, dineIn)).toMatchObject({ total: "400.00", tax_amount: "0.00" });
    }
  });
  it("GST on top uses each dish's own rate", () => {
    const t = offlineBillTotals([line({}), line({ id: "l2", menu_item: "m2", quantity: "1", unit_price: "100.00" })], menu, ctx(), dineIn);
    expect(t).toMatchObject({ subtotal: "500.00", tax_amount: "38.00", total: "538.00", round_off: "0.00" });
  });
  it("takes item discounts and complimentary dishes off", () => {
    const t = offlineBillTotals(
      [line({ discount_type: "percent", discount_value: "10", discount_amount: "40.00" }), line({ id: "l2", discount_type: "nc", discount_value: "100", discount_amount: "400.00" })],
      menu, ctx({ prices_include_tax: true }), dineIn,
    );
    expect(t.total).toBe("360.00");
  });
  it("a free or discounted dish raised offline stays free / discounted", () => {
    const t = offlineBillTotals(
      [line({ quantity: "3", discount_type: "nc", discount_value: "100", discount_amount: "200.00" }), line({ id: "l2", quantity: "3", discount_type: "percent", discount_value: "10", discount_amount: "20.00" })],
      menu, ctx({ prices_include_tax: true }), dineIn,
    );
    expect(t.total).toBe("540.00");
  });
  it("a dish switched off since it was ordered takes the menu's usual rate", () => {
    const usual = [...menu, { id: "m3", tax_rate: "5.00", packing_charge: "0.00" }];
    expect(offlineBillTotals([line({ menu_item: "gone" })], usual, ctx(), dineIn).total).toBe("420.00");
  });
  it("packs a parcel per plate, never a complimentary one", () => {
    const shop = ctx({ tax_enabled: false, packing_charge_enabled: true });
    const t = offlineBillTotals([line({}), line({ id: "l2", discount_type: "nc", discount_value: "100", discount_amount: "400.00" })], menu, shop, { parcel: true });
    expect(t).toMatchObject({ packing_charge_amount: "20.00", total: "420.00" });
  });
});
