import { describe, expect, it } from "vitest";

import { DISCOUNT_REASONS, NC_REASONS } from "@/components/pos/ReasonSheet";
import { formatCurrency } from "@/lib/money";
import {
  adjustmentTotals,
  canAdjustLine,
  LINE_DISCOUNT_OFFLINE_MESSAGE,
  lineDiscountApproval,
  lineDiscountLabel,
  lineDiscountNeedsApproval,
  lineDiscountOf,
  lineDiscountRequest,
  lineDiscountValueError,
  lineGross,
  lineNet,
  previewLineDiscount,
  receiptDiscountLabel,
  sameLineDiscount,
  sanitizeDiscountInput,
  trimNumber,
  validateLineDiscount,
} from "@/lib/pos/lineDiscounts";
import { orderLinesTotal } from "@/lib/pos/tableMoves";
import type { OrderLine } from "@/lib/pos/types";

const inr = (v: string | number | null | undefined) => formatCurrency(v, "INR");

function line(extra: Partial<OrderLine> = {}): OrderLine {
  return { id: "l1", name_snapshot: "Masala Dosa", quantity: "2", unit_price: "120.00", status: "served", ...extra };
}

describe("lineGross", () => {
  it("is qty × unit price, exact", () => {
    expect(lineGross(line())).toBe("240.00");
    expect(lineGross(line({ quantity: "3.000", unit_price: "19.99" }))).toBe("59.97");
    expect(lineGross(line({ quantity: "1.5", unit_price: "100" }))).toBe("150.00");
  });
});

describe("previewLineDiscount", () => {
  it("percent: gross × v / 100, half-up to the paisa", () => {
    expect(previewLineDiscount("240.00", "percent", "10")).toEqual({ amount: "24.00", net: "216.00" });
    // 12.49875 → 12.50
    expect(previewLineDiscount("99.99", "percent", "12.5")).toEqual({ amount: "12.50", net: "87.49" });
    // 0.005 → 0.01 (half-up, no float drift)
    expect(previewLineDiscount("0.10", "percent", "5")).toEqual({ amount: "0.01", net: "0.09" });
    // 3.336333 → 3.34
    expect(previewLineDiscount("10.01", "percent", "33.33").amount).toBe("3.34");
  });

  it("percent is clamped to 0–100 %", () => {
    expect(previewLineDiscount("240.00", "percent", "100")).toEqual({ amount: "240.00", net: "0.00" });
    expect(previewLineDiscount("240.00", "percent", "150").amount).toBe("240.00");
    expect(previewLineDiscount("240.00", "percent", "-5").amount).toBe("0.00");
    expect(previewLineDiscount("240.00", "percent", "").amount).toBe("0.00");
  });

  it("fixed: money off the whole line, capped at the line value", () => {
    expect(previewLineDiscount("240.00", "fixed", "20")).toEqual({ amount: "20.00", net: "220.00" });
    expect(previewLineDiscount("240.00", "fixed", "500")).toEqual({ amount: "240.00", net: "0.00" });
    expect(previewLineDiscount("0.30", "fixed", "0.10")).toEqual({ amount: "0.10", net: "0.20" });
  });

  it("nc takes the whole line; none takes nothing", () => {
    expect(previewLineDiscount("240.00", "nc", "")).toEqual({ amount: "240.00", net: "0.00" });
    expect(previewLineDiscount("240.00", "none", "50")).toEqual({ amount: "0.00", net: "240.00" });
  });
});

describe("lineDiscountOf / lineNet / adjustmentTotals", () => {
  it("defaults to none for an older API or an unknown type", () => {
    expect(lineDiscountOf(line())).toEqual({ type: "none", value: "0", reason: "", amount: "0.00" });
    expect(lineDiscountOf(line({ discount_type: "bogus" as never, discount_amount: "5" })).type).toBe("none");
  });

  it("uses the server's discount_amount, nc value 100, and falls back when it is missing", () => {
    expect(
      lineDiscountOf(line({ discount_type: "percent", discount_value: "10.00", discount_reason: "Regular", discount_amount: "24.00" })),
    ).toEqual({ type: "percent", value: "10.00", reason: "Regular", amount: "24.00" });
    expect(lineDiscountOf(line({ discount_type: "nc", discount_value: "0" })).value).toBe("100");
    expect(lineDiscountOf(line({ discount_type: "nc" })).amount).toBe("240.00");
  });

  it("net = gross − discount_amount, never negative", () => {
    expect(lineNet(line({ discount_type: "fixed", discount_value: "20", discount_amount: "20.00" }))).toBe("220.00");
    expect(lineNet(line({ discount_type: "nc", discount_amount: "240.00" }))).toBe("0.00");
    expect(lineNet(line({ discount_type: "fixed", discount_amount: "999" }))).toBe("0.00");
    expect(lineNet(line())).toBe("240.00");
  });

  it("totals split item discounts and complimentary, skipping void lines", () => {
    const totals = adjustmentTotals([
      line({ id: "a", discount_type: "percent", discount_value: "10", discount_amount: "24.00" }),
      line({ id: "b", quantity: "1", unit_price: "80.00", discount_type: "nc", discount_amount: "80.00" }),
      line({ id: "c", quantity: "1", unit_price: "0.10" }),
      line({ id: "d", status: "void", discount_type: "nc", discount_amount: "240.00" }),
    ]);
    expect(totals).toEqual({
      gross: "320.10",
      itemDiscount: "24.00",
      noCharge: "80.00",
      net: "216.10",
      ncLines: 1,
    });
  });

  it("move-sheet ticket totals use the nets", () => {
    expect(
      orderLinesTotal({ lines: [line({ discount_type: "nc", discount_amount: "240.00" }), line({ id: "l2", quantity: "1" })] }),
    ).toBe("120.00");
  });
});

describe("lineDiscountNeedsApproval (mirrors the server rule)", () => {
  const cases: [string, Parameters<typeof lineDiscountNeedsApproval>[0], Parameters<typeof lineDiscountNeedsApproval>[1], boolean][] = [
    ["turn on nc", { type: "none" }, { type: "nc" }, true],
    ["turn on percent", { type: "none" }, { type: "percent", value: "5" }, true],
    ["raise percent", { type: "percent", value: "10" }, { type: "percent", value: "15" }, true],
    ["raise fixed by a paisa", { type: "fixed", value: "20" }, { type: "fixed", value: "20.01" }, true],
    ["switch percent → fixed", { type: "percent", value: "10" }, { type: "fixed", value: "1" }, true],
    ["switch nc → percent", { type: "nc", value: "100" }, { type: "percent", value: "5" }, true],
    ["lower percent", { type: "percent", value: "10" }, { type: "percent", value: "5" }, false],
    ["same value (reason-only edit)", { type: "percent", value: "10.00" }, { type: "percent", value: "10" }, false],
    ["nc reason edit", { type: "nc", value: "100" }, { type: "nc" }, false],
    ["remove", { type: "nc", value: "100" }, { type: "none" }, false],
  ];
  it.each(cases)("%s", (_label, before, after, expected) => {
    expect(lineDiscountNeedsApproval(before, after)).toBe(expected);
  });
});

describe("validation and input", () => {
  it("checks the value first, then the reason", () => {
    expect(validateLineDiscount({ type: "percent", value: "", reason: "" })).toBe("Enter the percent off.");
    expect(validateLineDiscount({ type: "percent", value: "0", reason: "Regular" })).toMatch(/more than 0 and at most 100/);
    expect(validateLineDiscount({ type: "percent", value: "100.01", reason: "Regular" })).toMatch(/at most 100/);
    expect(validateLineDiscount({ type: "percent", value: "12.345", reason: "Regular" })).toMatch(/like 10 or 12.5/);
    expect(validateLineDiscount({ type: "fixed", value: "", reason: "x" })).toBe("Enter the amount off.");
    expect(validateLineDiscount({ type: "fixed", value: "0.00", reason: "Regular" })).toBe("Amount must be more than 0.");
    expect(validateLineDiscount({ type: "fixed", value: "20", reason: "ok" })).toMatch(/at least 3 characters/);
    expect(validateLineDiscount({ type: "nc", value: "", reason: "  ab  " })).toMatch(/at least 3 characters/);
    expect(validateLineDiscount({ type: "nc", value: "", reason: "Staff meal" })).toBeNull();
    expect(validateLineDiscount({ type: "percent", value: "100", reason: "Promotion" })).toBeNull();
    expect(validateLineDiscount({ type: "none", value: "", reason: "" })).toBeNull();
    expect(lineDiscountValueError("fixed", "500")).toBeNull(); // capped by the server, not refused
  });

  it("sanitises typed values to digits + one dot + 2 decimals", () => {
    expect(sanitizeDiscountInput("12.345")).toBe("12.34");
    expect(sanitizeDiscountInput("1.2.3")).toBe("1.23");
    expect(sanitizeDiscountInput("₹ 5a0")).toBe("50");
    expect(sanitizeDiscountInput(".5")).toBe("0.5");
    expect(sanitizeDiscountInput("")).toBe("");
  });

  it("trims numbers for labels and requests", () => {
    expect(trimNumber("10.00")).toBe("10");
    expect(trimNumber("12.50")).toBe("12.5");
    expect(trimNumber("abc")).toBe("0");
  });

  it("knows an unchanged draft", () => {
    const cur = { type: "percent" as const, value: "10.00", reason: "Regular" };
    expect(sameLineDiscount({ type: "percent", value: "10", reason: " Regular " }, cur)).toBe(true);
    expect(sameLineDiscount({ type: "percent", value: "11", reason: "Regular" }, cur)).toBe(false);
    expect(sameLineDiscount({ type: "percent", value: "10", reason: "Promotion" }, cur)).toBe(false);
    expect(sameLineDiscount({ type: "nc", value: "", reason: "Staff meal" }, { type: "nc", value: "100", reason: "Staff meal" })).toBe(true);
  });
});

describe("labels", () => {
  it("short label for the ticket line (tenant money formatter)", () => {
    expect(lineDiscountLabel({ type: "nc", value: "100" }, inr)).toBe("Complimentary");
    expect(lineDiscountLabel({ type: "percent", value: "10.00" }, inr)).toBe("−10 %");
    expect(lineDiscountLabel({ type: "fixed", value: "20" }, inr)).toBe("−₹20.00");
    // Fixed shows what was actually taken off (capped at the line).
    expect(lineDiscountLabel({ type: "fixed", value: "500", amount: "240.00" }, inr)).toBe("−₹240.00");
    expect(lineDiscountLabel({ type: "none", value: "0" }, inr)).toBe("");
    const usd = (v: string | number | null | undefined) => formatCurrency(v, "USD");
    expect(lineDiscountLabel({ type: "fixed", value: "2" }, usd)).not.toMatch(/₹/);
  });

  it("receipt row label as the thermal print words it", () => {
    expect(receiptDiscountLabel({ type: "nc", value: "100", reason: "Staff meal" })).toBe("Complimentary (Staff meal)");
    expect(receiptDiscountLabel({ type: "percent", value: "10.00", reason: "Regular" })).toBe("Discount 10% (Regular)");
    expect(receiptDiscountLabel({ type: "fixed", value: "20", reason: "" })).toBe("Discount");
  });
});

describe("request + approval binding", () => {
  it("builds the POST body (nc ignores value, none needs no reason)", () => {
    expect(lineDiscountRequest("nc", "55", " Kitchen error ")).toEqual({ discount_type: "nc", reason: "Kitchen error" });
    expect(lineDiscountRequest("percent", "10.00", "Regular")).toEqual({
      discount_type: "percent",
      discount_value: "10",
      reason: "Regular",
    });
    expect(lineDiscountRequest("fixed", "20.5", "Promo")).toEqual({
      discount_type: "fixed",
      discount_value: "20.5",
      reason: "Promo",
    });
    expect(lineDiscountRequest("none", "10", "whatever")).toEqual({ discount_type: "none" });
  });

  it("binds the token to the line (and value + unit for percent / fixed)", () => {
    expect(lineDiscountApproval("l1", "nc", "")).toEqual({ action: "no_charge", objectType: "OrderLine", objectId: "l1" });
    expect(lineDiscountApproval("l1", "percent", "10.00")).toEqual({
      action: "discount",
      objectType: "OrderLine",
      objectId: "l1",
      amount: "10",
      amountUnit: "percent",
    });
    expect(lineDiscountApproval("l1", "fixed", "20")).toMatchObject({ action: "discount", amount: "20", amountUnit: "money" });
    expect(lineDiscountApproval("l1", "none", "", "nc").action).toBe("no_charge");
    expect(lineDiscountApproval("l1", "none", "", "percent").action).toBe("discount");
  });
});

describe("canAdjustLine", () => {
  const ctx = { orderActive: true, openInvoiceId: "inv-open" };
  it("allows unbilled lines and lines on the open bill", () => {
    expect(canAdjustLine({ status: "pending", invoice: null }, ctx)).toBe(true);
    expect(canAdjustLine({ status: "served", invoice: "inv-open" }, ctx)).toBe(true);
  });
  it("refuses void lines, closed bills and inactive orders", () => {
    expect(canAdjustLine({ status: "void", invoice: null }, ctx)).toBe(false);
    expect(canAdjustLine({ status: "served", invoice: "inv-closed" }, ctx)).toBe(false);
    expect(canAdjustLine({ status: "served", invoice: "inv-open" }, { ...ctx, openInvoiceId: null })).toBe(false);
    expect(canAdjustLine({ status: "served", invoice: null }, { ...ctx, orderActive: false })).toBe(false);
  });
});

describe("presets", () => {
  it("NC reasons sit next to the discount reasons", () => {
    expect(NC_REASONS).toEqual(["Staff meal", "Owner's guest", "Guest complaint", "Kitchen error", "Tasting / promo"]);
    expect(DISCOUNT_REASONS.length).toBeGreaterThan(0);
    expect(LINE_DISCOUNT_OFFLINE_MESSAGE).toMatch(/^Discounts need a connection/);
  });
});
