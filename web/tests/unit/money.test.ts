import { describe, expect, it } from "vitest";

import { currencySymbol, formatCurrency, formatMenuMoney } from "@/lib/money";

describe("formatCurrency", () => {
  it("formats INR with the rupee symbol and Indian grouping", () => {
    expect(formatCurrency("123456.5", "INR")).toBe("₹1,23,456.50");
  });

  it("uses the given currency, not a hardcoded symbol", () => {
    const out = formatCurrency(10, "USD");
    expect(out).toMatch(/\$|US\$/);
    expect(out).not.toMatch(/₹/);
    expect(formatCurrency(10, "aed")).toMatch(/AED/);
  });

  it("treats empty and garbage amounts as zero", () => {
    expect(formatCurrency(null, "INR")).toBe("₹0.00");
    expect(formatCurrency("abc", "INR")).toBe("₹0.00");
  });

  it("falls back to a plain number for an unknown currency code", () => {
    expect(formatCurrency(5, "NOT-A-CODE")).toBe("5.00");
  });
});

describe("currencySymbol", () => {
  it("returns the symbol for a field label", () => {
    expect(currencySymbol("INR")).toBe("₹");
    expect(currencySymbol("inr")).toBe("₹");
    expect(currencySymbol("AED")).toMatch(/AED|د\.إ/);
  });
});

describe("formatMenuMoney", () => {
  it("drops .00 on whole amounts and keeps real decimals", () => {
    expect(formatMenuMoney("140.00", "INR")).toBe("₹140");
    expect(formatMenuMoney("1400", "INR")).toBe("₹1,400");
    expect(formatMenuMoney("140.50", "INR")).toBe("₹140.50");
  });

  it("uses the given currency, never a hardcoded symbol", () => {
    expect(formatMenuMoney("10.00", "AED")).toMatch(/AED/);
    expect(formatMenuMoney("10.00", "AED")).not.toMatch(/₹/);
    expect(formatMenuMoney("5", "NOT-A-CODE")).toBe("5");
  });
});
