import { afterEach, describe, expect, it } from "vitest";

import {
  addToCart,
  buildQuickSaleBody,
  cartCount,
  cartEntryForItem,
  cartEntryFromSheet,
  cashGivenChips,
  compactPriceText,
  groupMenuRows,
  prefersMenuList,
  searchMenu,
  changeDue,
  changedTotal,
  estimateQuickTotal,
  loadPosHome,
  offlineQuickSaleBody,
  posHomePath,
  quickAddNeedsSheet,
  roleCanBill,
  savePosHome,
  setCartQty,
  type QuickCartLine,
} from "@/lib/pos/quickBill";
import type { MenuItem } from "@/lib/pos/types";

function item(over: Partial<MenuItem> = {}): MenuItem {
  return {
    id: "tea",
    name: "Tea",
    category_name: "Hot",
    base_price: "15.00",
    currency_code: "INR",
    is_veg: true,
    variants: [],
    modifier_groups: [],
    tax_rate: "5.00",
    packing_charge: "0.00",
    ...over,
  };
}

/** Cart row with a given price / qty / rate (packing optional). */
function row(unit: string, qty: number, rate: string, packing = "0.00", id = `${unit}-${rate}`): QuickCartLine {
  return {
    key: id,
    menu_item_id: id,
    variant_id: null,
    name: id,
    modifier_names: [],
    modifier_option_ids: [],
    kitchen_note: "",
    unit_price: unit,
    qty,
    tax_rate: rate,
    packing_unit: packing,
  };
}

const INR = { currency_code: "INR", tax_regime: "regular" };

describe("quickAddNeedsSheet", () => {
  it("adds plain and one-size items at once", () => {
    expect(quickAddNeedsSheet(item())).toBe(false);
    expect(quickAddNeedsSheet(item({ variants: [{ id: "v", name: "Cup", price: "15.00" }] }))).toBe(false);
  });

  it("opens the sheet for 2+ sizes or a required option group", () => {
    expect(
      quickAddNeedsSheet(
        item({
          variants: [
            { id: "s", name: "Small", price: "15.00" },
            { id: "l", name: "Large", price: "25.00" },
          ],
        }),
      ),
    ).toBe(true);
    const group = { id: "g", name: "Sugar", min_select: 1, max_select: 1, options: [{ id: "o", name: "No sugar", price: "0.00" }] };
    expect(quickAddNeedsSheet(item({ modifier_groups: [group] }))).toBe(true);
    expect(quickAddNeedsSheet(item({ modifier_groups: [{ ...group, min_select: 0 }] }))).toBe(false);
  });
});

describe("cart", () => {
  it("merges the same item and keeps new rows at the bottom", () => {
    let cart = addToCart([], cartEntryForItem(item()));
    cart = addToCart(cart, cartEntryForItem(item({ id: "vada", name: "Vada", base_price: "12.00" })));
    cart = addToCart(cart, cartEntryForItem(item()));
    expect(cart.map((l) => [l.name, l.qty])).toEqual([
      ["Tea", 2],
      ["Vada", 1],
    ]);
    expect(cartCount(cart)).toBe(3);
  });

  it("uses the only size's name and price", () => {
    const e = cartEntryForItem(item({ variants: [{ id: "cup", name: "Cup", price: "18.00" }] }));
    expect(e).toMatchObject({ variant_id: "cup", name: "Tea (Cup)", unit_price: "18.00" });
  });

  it("keeps different options or notes on their own rows; option prices go into the unit price", () => {
    const shake = item({
      id: "shake",
      name: "Shake",
      base_price: "120.00",
      variants: [
        { id: "r", name: "Regular", price: "120.00" },
        { id: "l", name: "Large", price: "150.00" },
      ],
      modifier_groups: [
        {
          id: "g",
          name: "Add",
          min_select: 0,
          max_select: 2,
          options: [
            { id: "ice", name: "Ice cream", price: "30.00" },
            { id: "nuts", name: "Nuts", price: "15.50" },
          ],
        },
      ],
    });
    const withIce = cartEntryFromSheet(shake, "l", ["ice"], "");
    expect(withIce).toMatchObject({ name: "Shake (Large)", unit_price: "180.00", modifier_names: ["Ice cream"] });
    let cart = addToCart([], withIce, 2);
    cart = addToCart(cart, cartEntryFromSheet(shake, "l", ["ice", "nuts"], ""));
    cart = addToCart(cart, cartEntryFromSheet(shake, "l", ["ice"], "less sugar"));
    cart = addToCart(cart, cartEntryFromSheet(shake, "l", ["ice"], ""));
    expect(cart.map((l) => [l.unit_price, l.qty, l.kitchen_note])).toEqual([
      ["180.00", 3, ""],
      ["195.50", 1, ""],
      ["180.00", 1, "less sugar"],
    ]);
  });

  it("sets and removes quantities, capped at 999", () => {
    let cart = addToCart([], cartEntryForItem(item()));
    const key = cart[0].key;
    cart = setCartQty(cart, key, 5);
    expect(cart[0].qty).toBe(5);
    cart = setCartQty(cart, key, 5000);
    expect(cart[0].qty).toBe(999);
    cart = addToCart(cart, cartEntryForItem(item()));
    expect(cart[0].qty).toBe(999);
    expect(setCartQty(cart, key, 0)).toEqual([]);
  });
});

// Expected numbers come from backend apps/billing/tax_engine.compute_bill on the same lines.
describe("estimateQuickTotal (matches billing/tax_engine.py)", () => {
  it("5 % on top, rounded to the rupee", () => {
    const t = estimateQuickTotal([row("15.00", 2, "5.00"), row("12.00", 1, "5.00")], INR);
    expect(t).toEqual({ subtotal: "42.00", packing: "0.00", tax: "2.10", round_off: "-0.10", total: "44.00" });
  });

  it("rounds each CGST / SGST half on its own", () => {
    expect(estimateQuickTotal([row("33.00", 1, "5.00")], INR)).toMatchObject({ tax: "1.66", round_off: "0.34", total: "35.00" });
  });

  it("tax-inclusive prices: the tax is inside the price", () => {
    const t = estimateQuickTotal([row("40.00", 3, "5.00", "0.00", "juice"), row("230.00", 1, "5.00", "0.00", "shake")], {
      ...INR,
      prices_include_tax: true,
    });
    expect(t).toMatchObject({ subtotal: "350.00", tax: "16.68", round_off: "0.00", total: "350.00" });
  });

  it("tax-inclusive half-paise rounds up like ROUND_HALF_UP", () => {
    expect(estimateQuickTotal([row("0.21", 1, "5.00")], { ...INR, prices_include_tax: true })).toMatchObject({
      tax: "0.02",
      total: "0.00",
    });
  });

  it("packing only on a parcel, and only when the shop charges it; taxed at the line's rate", () => {
    const cart = [row("160.00", 1, "18.00", "10.00")];
    const on = { ...INR, packing_charge_enabled: true };
    expect(estimateQuickTotal(cart, on, { parcel: true })).toEqual({
      subtotal: "160.00",
      packing: "10.00",
      tax: "30.60",
      round_off: "0.40",
      total: "201.00",
    });
    expect(estimateQuickTotal(cart, on, { parcel: false }).packing).toBe("0.00");
    expect(estimateQuickTotal(cart, INR, { parcel: true }).packing).toBe("0.00");
  });

  it("mixed rates", () => {
    expect(estimateQuickTotal([row("99.99", 1, "12.00"), row("0.50", 1, "28.00")], INR)).toMatchObject({
      subtotal: "100.49",
      tax: "12.14",
      round_off: "0.37",
      total: "113.00",
    });
  });

  it("composition and unregistered shops collect no tax but still round", () => {
    for (const tax_regime of ["composition", "unregistered"]) {
      expect(estimateQuickTotal([row("45.50", 1, "5.00")], { currency_code: "INR", tax_regime })).toMatchObject({
        tax: "0.00",
        round_off: "0.50",
        total: "46.00",
      });
    }
  });

  it("other currencies: one tax, no rupee rounding", () => {
    expect(estimateQuickTotal([row("10.25", 1, "5.00")], { currency_code: "AED" })).toMatchObject({
      tax: "0.51",
      round_off: "0.00",
      total: "10.76",
    });
  });

  it("empty cart is zero", () => {
    expect(estimateQuickTotal([], INR).total).toBe("0.00");
  });
});

describe("cash given", () => {
  it("offers the next round notes above the total", () => {
    expect(cashGivenChips("230.00")).toEqual(["250.00", "300.00", "500.00", "1000.00"]);
    expect(cashGivenChips("44.00")).toEqual(["50.00", "100.00", "200.00", "500.00"]);
    expect(cashGivenChips("212.50")).toEqual(["220.00", "250.00", "300.00", "500.00"]);
    expect(cashGivenChips("500.00")).toEqual(["1000.00"]);
    expect(cashGivenChips("0.00")).toEqual([]);
  });

  it("works out the change; null when short or blank", () => {
    expect(changeDue("230.00", "500")).toBe("270.00");
    expect(changeDue("230.00", "230")).toBe("0.00");
    expect(changeDue("230.00", "200")).toBeNull();
    expect(changeDue("230.00", "")).toBeNull();
  });
});

describe("quick-sale body", () => {
  const cart = [
    { ...row("15.00", 2, "5.00", "0.00", "tea"), menu_item_id: "tea" },
    { ...row("180.00", 1, "5.00", "0.00", "shake"), menu_item_id: "shake", variant_id: "l", modifier_option_ids: ["ice"], kitchen_note: "less sugar" },
  ];

  it("pay: lines, payment, expected total", () => {
    expect(
      buildQuickSaleBody(cart, { clientUuid: "u1", action: "pay", method: "upi", reference: " 1234 ", expectedTotal: "212.00", parcel: true }),
    ).toEqual({
      client_uuid: "u1",
      action: "pay",
      lines: [
        { menu_item_id: "tea", variant_id: null, quantity: "2" },
        { menu_item_id: "shake", variant_id: "l", quantity: "1", modifier_option_ids: ["ice"], kitchen_note: "less sugar" },
      ],
      payment: { method: "upi", reference: "1234" },
      expected_total: "212.00",
      is_parcel: true,
      table_label: "Takeaway",
    });
  });

  it("eat here is a Counter sale without packing", () => {
    const body = buildQuickSaleBody(cart, { clientUuid: "u", action: "bill" });
    expect(body.is_parcel).toBe(false);
    expect(body.table_label).toBe("Counter");
  });

  it("bill keeps the total check but has no payment; hold has neither", () => {
    const bill = buildQuickSaleBody(cart, { clientUuid: "u", action: "bill", expectedTotal: "212.00" });
    expect(bill.payment).toBeUndefined();
    expect(bill.expected_total).toBe("212.00");
    const hold = buildQuickSaleBody(cart, { clientUuid: "u", action: "hold", expectedTotal: "212.00" });
    expect(hold.payment).toBeUndefined();
    expect(hold.expected_total).toBeUndefined();
  });

  it("an offline replay never carries the total check", () => {
    const body = buildQuickSaleBody(cart, { clientUuid: "u", action: "pay", method: "cash", expectedTotal: "212.00" });
    expect(offlineQuickSaleBody(body).expected_total).toBeUndefined();
    expect(body.expected_total).toBe("212.00");
  });

  it("reads the real total from a 409 total_changed", () => {
    expect(changedTotal({ total: "215.00", expected_total: "212.00" })).toBe("215.00");
    expect(changedTotal({ amount_due: 99 })).toBe("99");
    expect(changedTotal(null)).toBeNull();
  });
});

describe("where the POS opens", () => {
  afterEach(() => window.localStorage.clear());

  it("Quick bill when the shop has no tables, Floor otherwise", () => {
    expect(posHomePath({ canBill: true, hasTables: false, saved: null })).toBe("/pos/counter");
    expect(posHomePath({ canBill: true, hasTables: true, saved: null })).toBe("/pos/floor");
    expect(posHomePath({ canBill: true, hasTables: null, saved: null })).toBe("/pos/floor");
  });

  it("the device's last choice wins; a role that can't bill always gets Floor", () => {
    expect(posHomePath({ canBill: true, hasTables: true, saved: "counter" })).toBe("/pos/counter");
    expect(posHomePath({ canBill: true, hasTables: false, saved: "floor" })).toBe("/pos/floor");
    expect(posHomePath({ canBill: false, hasTables: false, saved: "counter" })).toBe("/pos/floor");
  });

  it("remembers the choice per device", () => {
    expect(loadPosHome()).toBeNull();
    savePosHome("counter");
    expect(loadPosHome()).toBe("counter");
    window.localStorage.setItem("meelmate.pos.home", "junk");
    expect(loadPosHome()).toBeNull();
  });

  it("billing roles mirror the server", () => {
    expect(roleCanBill("cashier", false)).toBe(true);
    expect(roleCanBill("waiter", true)).toBe(true);
    expect(roleCanBill("waiter", false)).toBe(false);
    expect(roleCanBill("kitchen", true)).toBe(false);
    expect(roleCanBill(null, true)).toBe(false);
  });
});

describe("unpaid bills strip", async () => {
  const { billAge, unpaidBillTitle } = await import("@/components/pos/UnpaidBills");
  const at = Date.parse("2026-10-24T12:00:00Z");

  it("names a bill by token and label", () => {
    expect(unpaidBillTitle({ token_number: 23, label: "Counter", order_number: "ORD-1" })).toBe("Token 23 · Counter");
    expect(unpaidBillTitle({ token_number: null, label: "T4", order_number: "ORD-1" })).toBe("T4");
    expect(unpaidBillTitle({ token_number: null, label: "", order_number: "ORD-1" })).toBe("ORD-1");
  });

  it("shows how long the bill has waited", () => {
    expect(billAge("2026-10-24T11:59:30Z", at)).toBe("now");
    expect(billAge("2026-10-24T11:56:00Z", at)).toBe("4 min");
    expect(billAge("2026-10-24T10:55:00Z", at)).toBe("1 h 5 min");
    expect(billAge("2026-10-21T12:00:00Z", at)).toBe("3 d");
    expect(billAge("not a date", at)).toBe("now");
  });
});

// Same cart as backend apps/orders/tests/test_quick_sale.py QuickSaleTaxTotalsTests:
// 3 × Tea 12.00 at 5 % + 1 × Puff 25.00 at 18 % (5.00 packing on the Puff).
describe("estimateQuickTotal = server quick-sale totals", () => {
  const cart = [row("12.00", 3, "5.00", "0.00", "tea"), row("25.00", 1, "18.00", "5.00", "puff")];
  const pack = { packing_charge_enabled: true };

  it("regular shop", () => {
    expect(estimateQuickTotal(cart, INR)).toMatchObject({ tax: "6.30", round_off: "-0.30", total: "67.00" });
    expect(estimateQuickTotal(cart, { ...INR, ...pack }, { parcel: true }).total).toBe("73.00");
  });

  it("tax-inclusive shop", () => {
    expect(estimateQuickTotal(cart, { ...INR, prices_include_tax: true })).toMatchObject({ tax: "5.54", total: "61.00" });
    expect(estimateQuickTotal(cart, { ...INR, ...pack, prices_include_tax: true }, { parcel: true }).total).toBe("66.00");
  });

  it("composition shop", () => {
    const comp = { currency_code: "INR", tax_regime: "composition" };
    expect(estimateQuickTotal(cart, comp)).toMatchObject({ tax: "0.00", total: "61.00" });
    expect(estimateQuickTotal(cart, { ...comp, ...pack }, { parcel: true }).total).toBe("66.00");
  });
});

describe("menu list (no photos)", () => {
  it("uses the list when fewer than half of the items have a photo", () => {
    expect(prefersMenuList([])).toBe(false);
    expect(prefersMenuList([{ image_url: null }, { image_url: "" }, { image_url: "a.jpg" }])).toBe(true);
    expect(prefersMenuList([{ image_url: "a.jpg" }, { image_url: null }])).toBe(false);
    expect(prefersMenuList([{ image_url: "  " }])).toBe(true);
  });

  it("drops .00 from whole prices only", () => {
    expect(compactPriceText("₹140.00–₹520.00")).toBe("₹140–₹520");
    expect(compactPriceText("₹1,200.00")).toBe("₹1,200");
    expect(compactPriceText("$3.50")).toBe("$3.50");
    expect(compactPriceText("₹10.005")).toBe("₹10.005");
  });

  it("groups rows in chip order with the rest under Other", () => {
    const rows = [
      { id: "1", category_name: "Drinks" },
      { id: "2", category_name: "Mandhi" },
      { id: "3", category_name: "" },
      { id: "4", category_name: "Mandhi" },
    ];
    expect(groupMenuRows(rows, ["Mandhi", "Alfaham", "Drinks"]).map((g) => [g.name, g.items.map((i) => i.id)])).toEqual([
      ["Mandhi", ["2", "4"]],
      ["Drinks", ["1"]],
      ["Other", ["3"]],
    ]);
  });
});

describe("late unpaid bills", () => {
  it("is late from 30 minutes", async () => {
    const { isLateBill } = await import("@/components/pos/UnpaidBills");
    const now = Date.parse("2026-10-24T12:00:00Z");
    expect(isLateBill("2026-10-24T11:30:00Z", now)).toBe(true);
    expect(isLateBill("2026-10-24T11:31:00Z", now)).toBe(false);
    expect(isLateBill("not a date", now)).toBe(false);
  });
});

describe("quick bill search order", () => {
  const menu = [
    { id: "a", name: "Alfaham", short_code: "" },
    { id: "km", name: "Kanthari mandhi", short_code: "" },
    { id: "ppam", name: "Peri peri alfaham mandhi", short_code: "" },
    { id: "cm", name: "Chicken mandhi", short_code: "12" },
    { id: "kam", name: "Kanthari alfaham mandhi", short_code: "" },
    { id: "w", name: "Water bottle 1 L", short_code: "" },
  ];
  const ids = (q: string, top?: Map<string, number>) => searchMenu(menu, q, top).map((m) => m.id);

  it("short code first, then first letters of words", () => {
    expect(ids("12")[0]).toBe("cm");
    expect(ids("km")[0]).toBe("km");
    expect(ids("KM")[0]).toBe("km");
    expect(ids("pam")[0]).toBe("ppam"); // P(eri) A(lfaham) M(andhi): consecutive words
    expect(ids("wb")).toEqual(["w"]);
  });

  it("then a word start, then anywhere in the name", () => {
    // "man": word start in every mandhi; none has it as initials
    expect(ids("man")).toEqual(["km", "ppam", "cm", "kam"]);
    expect(ids("ham")).toEqual(["a", "ppam", "kam"]); // inside "alfaham"
    expect(ids("zzz")).toEqual([]);
  });

  it("top sellers first within the same rank", () => {
    const top = new Map([["kam", 0], ["cm", 1]]);
    expect(ids("mandhi", top)).toEqual(["kam", "cm", "km", "ppam"]);
  });
});

