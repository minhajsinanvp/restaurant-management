import { describe, expect, it } from "vitest";

import { approvalRequestBody } from "@/lib/approvalBinding";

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
