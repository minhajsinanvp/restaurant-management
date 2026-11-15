import { describe, expect, it } from "vitest";

import type { DayReport } from "@/lib/admin/dayReport";
import {
  statementPrintBody,
  statementPrintMessage,
  buildSalesStatement,
  readStatementPaper,
  saveStatementPaper,
  STATEMENT_PAPER_KEY,
  statementPageCss,
} from "@/lib/admin/salesStatement";
import { formatBusinessDate } from "@/lib/datetime";
import { formatCurrency } from "@/lib/money";

function report(over: Partial<DayReport> = {}): DayReport {
  return {
    date: "2026-11-14",
    date_from: "2026-11-14",
    date_to: "2026-11-14",
    timezone: "Asia/Kolkata",
    currency_code: "INR",
    branch: null,
    branch_scope: "all",
    closed_invoices: 12,
    sales_total: "4520.00",
    tax_total: "0.00",
    subtotal: "4600.00",
    payments_by_method: { cash: "3000.00", upi: "1520.00", card: "0.00" },
    payments_total: "4520.00",
    tips_total: "0.00",
    voids_count: 0,
    voids_qty: "0",
    open_orders: 0,
    top_items: [],
    credit_notes_count: 0,
    credit_notes_total: "0.00",
    net_sales_total: "4520.00",
    shop_name: "Mazak",
    discount_total: "80.00",
    item_sales: [
      { name: "Alfaham (Quarter)", quantity: "6.000", revenue: "1200.00" },
      { name: "Alfaham (Full)", quantity: "2.000", revenue: "1100.00" },
      { name: "Lime juice", quantity: "1.500", revenue: "45.00" },
    ],
    ...over,
  };
}

const day = (ymd: string) => formatBusinessDate(ymd);
const inr = (v: string) => formatCurrency(v, "INR");

describe("buildSalesStatement", () => {
  it("prints the sales lines, discount and net, no GST when there is none", () => {
    const s = buildSalesStatement(report(), "2026-11-14T15:30:00Z");
    expect(s.shopName).toBe("Mazak");
    expect(s.period).toEqual({ from: day("2026-11-14"), to: day("2026-11-14"), oneDay: true });
    expect(s.sales).toEqual([
      { label: "Bills", value: "12" },
      { label: "Item sales", value: inr("4600.00") },
      { label: "Discounts", value: `- ${inr("80.00")}` },
      { label: "Bill total", value: inr("4520.00"), strong: true },
      { label: "Net sales", value: inr("4520.00"), strong: true },
    ]);
    // Printed in the shop's time zone, 12-hour: 15:30 UTC = 9:00 PM IST.
    expect(s.printedAt).toMatch(/9:00\s?PM/i);
    expect(s.itemsNote).toBe("Item amounts are before discounts");
    expect(buildSalesStatement(report({ discount_total: "0.00" })).itemsNote).toBe("");
    expect(buildSalesStatement(report({ tax_total: "5.00" })).itemsNote).toBe(
      "Item amounts include GST, before discounts",
    );
  });

  it("always lists Cash, UPI and Card; tips only when there are some", () => {
    const s = buildSalesStatement(report());
    expect(s.money.map((r) => r.label)).toEqual(["Cash", "UPI", "Card", "Total received"]);
    expect(s.money[2].value).toBe(inr("0"));
    const tipped = buildSalesStatement(report({ tips_total: "50.00" }));
    expect(tipped.money.at(-1)).toEqual({ label: "Tips", value: inr("50.00") });
  });

  it("adds GST and refunds when the period has them", () => {
    const s = buildSalesStatement(
      report({
        tax_total: "215.24",
        discount_total: "0.00",
        credit_notes_count: 1,
        credit_notes_total: "120.00",
        net_sales_total: "4400.00",
      }),
    );
    expect(s.sales.map((r) => r.label)).toEqual([
      "Bills",
      "Item sales",
      "GST",
      "Bill total",
      "Refunds (1)",
      "Net sales",
    ]);
    expect(s.sales[4].value).toBe(`- ${inr("120.00")}`);
    expect(s.sales[5].value).toBe(inr("4400.00"));
  });

  it("lists every item with its size, qty without trailing zeros, in the shop currency", () => {
    const s = buildSalesStatement(report({ currency_code: "AED" }));
    expect(s.items).toEqual([
      { name: "Alfaham (Quarter)", qty: "6", amount: formatCurrency("1200.00", "AED") },
      { name: "Alfaham (Full)", qty: "2", amount: formatCurrency("1100.00", "AED") },
      { name: "Lime juice", qty: "1.5", amount: formatCurrency("45.00", "AED") },
    ]);
    expect(s.itemsTopOnly).toBe(false);
  });

  it("shows a range From / To and the branch when scoped", () => {
    const s = buildSalesStatement(
      report({
        date_from: "2026-11-01",
        date_to: "2026-11-14",
        branch_scope: "branch",
        branch: { id: "b1", code: "east", name: "East" },
      }),
    );
    expect(s.period).toEqual({ from: day("2026-11-01"), to: day("2026-11-14"), oneDay: false });
    expect(s.branchName).toBe("East");
  });

  it("falls back to the top 10 by money on an older API", () => {
    const s = buildSalesStatement(
      report({
        item_sales: undefined,
        discount_total: undefined,
        shop_name: undefined,
        top_items: [
          { name: "Tea", quantity: "20.000", revenue: "200.00" },
          { name: "Biriyani", quantity: "2.000", revenue: "360.00" },
        ],
      }),
    );
    expect(s.items.map((i) => i.name)).toEqual(["Biriyani", "Tea"]);
    expect(s.itemsTopOnly).toBe(true);
    expect(s.shopName).toBe("");
    expect(s.sales.map((r) => r.label)).not.toContain("Discounts");
  });

  it("no closed bills: empty items, not 'top 10 only'", () => {
    const s = buildSalesStatement(report({ item_sales: [], closed_invoices: 0 }));
    expect(s.items).toEqual([]);
    expect(s.itemsTopOnly).toBe(false);
  });
});

describe("statement paper choice", () => {
  function memStore(initial: Record<string, string> = {}) {
    const data = { ...initial };
    return {
      data,
      getItem: (k: string) => (k in data ? data[k] : null),
      setItem: (k: string, v: string) => {
        data[k] = v;
      },
    };
  }

  it("defaults to 80 mm with nothing stored, junk stored, or no storage", () => {
    expect(readStatementPaper(memStore())).toBe("80mm");
    expect(readStatementPaper(memStore({ [STATEMENT_PAPER_KEY]: "letter" }))).toBe("80mm");
    expect(readStatementPaper(null)).toBe("80mm");
  });

  it("remembers A4 and reads it back", () => {
    const store = memStore();
    saveStatementPaper("a4", store);
    expect(store.data[STATEMENT_PAPER_KEY]).toBe("a4");
    expect(readStatementPaper(store)).toBe("a4");
    saveStatementPaper("80mm", store);
    expect(readStatementPaper(store)).toBe("80mm");
  });

  it("never throws when storage is blocked", () => {
    const blocked = {
      getItem: () => {
        throw new Error("SecurityError");
      },
      setItem: () => {
        throw new Error("QuotaExceededError");
      },
    };
    expect(readStatementPaper(blocked)).toBe("80mm");
    expect(() => saveStatementPaper("a4", blocked)).not.toThrow();
  });

  it("page rule: A4 with margins and page numbers, 80 mm unchanged", () => {
    const a4 = statementPageCss("a4");
    expect(a4).toContain("size: A4");
    expect(a4).toContain("margin: 14mm");
    expect(a4).toContain("counter(page)");
    expect(statementPageCss("80mm")).toBe("@media print { @page { size: auto; margin: 3mm; } }");
  });
});


describe("Print on bill printer (print app 1.3.0)", () => {
  it("sends the same sheet: period lines, two sections, items, note", () => {
    const one = statementPrintBody(buildSalesStatement(report(), "2026-11-15T10:50:00Z"));
    expect(one.period_lines).toHaveLength(1);
    expect(one.sections.map((x) => x.heading)).toEqual(["Sales", "Money received"]);
    expect(one.sections[0].rows.some((r) => r.label === "Net sales" && r.strong)).toBe(true);
    const range = statementPrintBody(
      buildSalesStatement(report({ date_from: "2026-11-01", date_to: "2026-11-14" }), "2026-11-15T10:50:00Z"),
    );
    expect(range.period_lines[0].startsWith("From ")).toBe(true);
    expect(range.period_lines[1].startsWith("To ")).toBe(true);
  });

  it("says what happened", () => {
    expect(statementPrintMessage({ status: "queued", reason: null, job_id: "j" })).toEqual({
      tone: "ok",
      text: "Sent to the bill printer.",
    });
    const old = statementPrintMessage({ status: "browser", reason: "print_app_too_old", job_id: null, min_print_app: "1.3.0" });
    expect(old.tone).toBe("warn");
    expect(old.text).toContain("1.3.0");
    expect(statementPrintMessage({ status: "browser", reason: "no_bill_printer", job_id: null }).text).toContain("Print now");
  });
});
