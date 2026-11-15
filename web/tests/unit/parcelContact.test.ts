import { describe, expect, it } from "vitest";

import {
  contactBody,
  contactText,
  hasContact,
  matchesContactSearch,
  PHONE_MESSAGE,
  phoneError,
  telHref,
} from "@/lib/pos/parcelContact";
import { buildQuickSaleBody, type QuickCartLine } from "@/lib/pos/quickBill";

// takeaway-tokens.md § Parcel contact — same rules as backend apps/orders/contact.py.
describe("parcel contact helpers", () => {
  it("accepts phones the server accepts", () => {
    for (const ok of ["", "9847012345", "+91 98470 12345", "0484-2345678", " 98470   12345 ", "12345"]) {
      expect(phoneError(ok), ok).toBeNull();
    }
    for (const bad of ["abc", "1234", "98470x12345", "1234567890123456", "++9198", "98--12345", "-98470"]) {
      expect(phoneError(bad), bad).toBe(PHONE_MESSAGE);
    }
  });

  it("squeezes spaces in the body and the text", () => {
    expect(contactBody({ name: "  Rahul   K ", phone: " 98470  12345" })).toEqual({
      parcel_name: "Rahul K",
      parcel_phone: "98470 12345",
    });
    expect(contactText({ parcel_name: "Rahul", parcel_phone: "98470 12345" })).toBe("Rahul · 98470 12345");
    expect(contactText({ parcel_name: "", parcel_phone: "98470 12345" })).toBe("98470 12345");
    expect(contactText({})).toBe("");
    expect(hasContact({ name: " ", phone: "" })).toBe(false);
    expect(hasContact({ parcel_name: "", parcel_phone: "12345" })).toBe(true);
  });

  it("makes a call link from digits", () => {
    expect(telHref("+91 98470-12345")).toBe("tel:+919847012345");
    expect(telHref("98470 12345")).toBe("tel:9847012345");
    expect(telHref("")).toBe("");
  });

  it("searches by name, phone digits or token", () => {
    const row = { parcel_name: "Rahul K", parcel_phone: "+91 98470 12345", token_number: 23, label: "Takeaway" };
    expect(matchesContactSearch("", row)).toBe(true);
    expect(matchesContactSearch("rahul", row)).toBe(true);
    expect(matchesContactSearch("12345", row)).toBe(true);
    expect(matchesContactSearch("470 123", row)).toBe(true);
    expect(matchesContactSearch("23", row)).toBe(true); // the token
    expect(matchesContactSearch("99", row)).toBe(false); // 2 digits: token only
    expect(matchesContactSearch("anu", row)).toBe(false);
    expect(matchesContactSearch("take", row)).toBe(true); // label
  });
});

describe("quick sale body carries the parcel contact", () => {
  const cart: QuickCartLine[] = [
    {
      key: "a",
      menu_item_id: "m1",
      variant_id: null,
      name: "Tea",
      unit_price: "10.00",
      qty: 1,
      modifier_option_ids: [],
      kitchen_note: "",
    } as unknown as QuickCartLine,
  ];
  const contact = { name: " Rahul ", phone: "98470 12345" };

  it("only on a takeaway with a contact", () => {
    const body = buildQuickSaleBody(cart, { clientUuid: "u", action: "bill", parcel: true, contact });
    expect(body.parcel_name).toBe("Rahul");
    expect(body.parcel_phone).toBe("98470 12345");
    const eatHere = buildQuickSaleBody(cart, { clientUuid: "u", action: "bill", parcel: false, contact });
    expect("parcel_name" in eatHere).toBe(false);
    const none = buildQuickSaleBody(cart, { clientUuid: "u", action: "bill", parcel: true, contact: { name: "", phone: "" } });
    expect("parcel_phone" in none).toBe(false);
  });
});
