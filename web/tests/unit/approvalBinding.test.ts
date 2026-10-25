import { describe, expect, it } from "vitest";

import { approvalForRetry, approvalRequestBody } from "@/lib/approvalBinding";

describe("approvalRequestBody", () => {
  it("sends only pin + action when unbound", () => {
    expect(approvalRequestBody("cash_variance", "1234")).toEqual({ pin: "1234", action: "cash_variance" });
  });

  it("binds object and money amount", () => {
    expect(
      approvalRequestBody("refund", "1234", { objectType: "Invoice", objectId: "inv-1", amount: 50 }),
    ).toEqual({
      pin: "1234",
      action: "refund",
      object_type: "Invoice",
      object_id: "inv-1",
      amount: "50.00",
      amount_unit: "money",
    });
  });

  it("keeps percent unit and skips blank amount / type without id", () => {
    expect(approvalRequestBody("discount", "1", { objectId: "x", amount: "12.5", amountUnit: "percent" }))
      .toMatchObject({ amount: "12.50", amount_unit: "percent", object_id: "x" });
    expect(approvalRequestBody("reprint", "1", { objectType: "Invoice", amount: "" })).toEqual({
      pin: "1",
      action: "reprint",
    });
  });
});

describe("approvalForRetry", () => {
  const discount = { objectType: "Invoice", objectId: "inv-1", amount: "10", amountUnit: "percent" as const };

  it("keeps the asked action and binding when the server names it or nothing", () => {
    expect(approvalForRetry("discount", discount, { action: "discount" })).toEqual({
      action: "discount",
      binding: discount,
      switched: false,
    });
    expect(approvalForRetry("discount", discount, null)).toMatchObject({ action: "discount", switched: false });
    expect(approvalForRetry("discount", discount, { detail: "x" })).toMatchObject({ action: "discount" });
    expect(approvalForRetry("discount", discount, { action: "  " })).toMatchObject({ action: "discount" });
  });

  it("switches to the server's action bound to the same object, without the amount", () => {
    expect(approvalForRetry("discount", discount, { action: "service_charge_remove" })).toEqual({
      action: "service_charge_remove",
      binding: { objectType: "Invoice", objectId: "inv-1" },
      switched: true,
    });
    expect(approvalForRetry("discount", undefined, { action: "service_charge_remove" })).toEqual({
      action: "service_charge_remove",
      binding: undefined,
      switched: true,
    });
  });
});

