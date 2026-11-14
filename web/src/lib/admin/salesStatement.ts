/**
 * Printed sales statement (Reports → Print): the DayReport turned into the lines of one
 * narrow sheet that prints on 80 mm thermal paper and on A4 — docs/v2/types/reporting.md
 * § Print sales statement.
 */

import type { DayReport, ItemSales } from "@/lib/admin/dayReport";
import { formatBusinessDate, formatDateTime } from "@/lib/datetime";
import { formatCurrency } from "@/lib/money";

export type StatementRow = { label: string; value: string; strong?: boolean };

export type StatementItem = { name: string; qty: string; amount: string };

export type SalesStatement = {
  shopName: string;
  /** Branch name when the report is scoped to one branch, else "". */
  branchName: string;
  /** "Sat, 14 Nov 2026" for one day; "From … / To …" lines for a range. */
  period: { from: string; to: string; oneDay: boolean };
  printedAt: string;
  sales: StatementRow[];
  money: StatementRow[];
  items: StatementItem[];
  /** True when an older API sent only the top 10 rows (no `item_sales`). */
  itemsTopOnly: boolean;
  /**
   * Item amounts are bill-line totals (price × qty + the line's GST, before discounts), so
   * with GST or discounts they do not add up to "Item sales": say so under the list.
   */
  itemsNote: string;
};

function hasAmount(value: string | number | null | undefined): boolean {
  const n = Number(value ?? 0);
  return Number.isFinite(n) && n !== 0;
}

/** A quantity without trailing zeros ("2.000" → "2", "1.500" → "1.5"). */
function qty(value: string): string {
  const n = Number(value);
  return (Number.isFinite(n) ? n : 0).toLocaleString("en-IN", { maximumFractionDigits: 3 });
}

/** Every item row to print, most money first (older API: the top 10 by money). */
function itemRows(report: DayReport): { rows: ItemSales[]; topOnly: boolean } {
  if (report.item_sales) return { rows: report.item_sales, topOnly: false };
  const top =
    report.top_items_by_revenue ??
    [...report.top_items].sort((a, b) => Number(b.revenue) - Number(a.revenue));
  return { rows: top, topOnly: top.length > 0 };
}

function itemsNote(report: DayReport): string {
  const gst = hasAmount(report.tax_total);
  const disc = hasAmount(report.discount_total);
  if (gst && disc) return "Item amounts include GST, before discounts";
  if (gst) return "Item amounts include GST";
  if (disc) return "Item amounts are before discounts";
  return "";
}

export function buildSalesStatement(
  report: DayReport,
  printedAtIso: string = new Date().toISOString(),
): SalesStatement {
  const money = (v: string | number | null | undefined) => formatCurrency(v, report.currency_code);
  const sales: StatementRow[] = [
    { label: "Bills", value: String(report.closed_invoices) },
    { label: "Item sales", value: money(report.subtotal) },
  ];
  if (hasAmount(report.discount_total)) {
    sales.push({ label: "Discounts", value: `- ${money(report.discount_total)}` });
  }
  if (hasAmount(report.tax_total)) {
    sales.push({ label: "GST", value: money(report.tax_total) });
  }
  sales.push({ label: "Bill total", value: money(report.sales_total), strong: true });
  if ((report.credit_notes_count ?? 0) > 0 || hasAmount(report.credit_notes_total)) {
    const n = report.credit_notes_count ?? 0;
    sales.push({
      label: n > 0 ? `Refunds (${n})` : "Refunds",
      value: `- ${money(report.credit_notes_total)}`,
    });
  }
  sales.push({
    label: "Net sales",
    value: money(report.net_sales_total ?? report.sales_total),
    strong: true,
  });

  const moneyRows: StatementRow[] = [
    { label: "Cash", value: money(report.payments_by_method.cash) },
    { label: "UPI", value: money(report.payments_by_method.upi) },
    { label: "Card", value: money(report.payments_by_method.card) },
    { label: "Total received", value: money(report.payments_total), strong: true },
  ];
  if (hasAmount(report.tips_total)) {
    moneyRows.push({ label: "Tips", value: money(report.tips_total) });
  }

  const { rows, topOnly } = itemRows(report);
  return {
    shopName: report.shop_name ?? "",
    branchName: report.branch_scope === "branch" && report.branch ? report.branch.name : "",
    period: {
      from: formatBusinessDate(report.date_from),
      to: formatBusinessDate(report.date_to),
      oneDay: report.date_from === report.date_to,
    },
    printedAt: formatDateTime(printedAtIso, "", report.timezone ? { timeZone: report.timezone } : undefined),
    sales,
    money: moneyRows,
    items: rows.map((r) => ({ name: r.name, qty: qty(r.quantity), amount: money(r.revenue) })),
    itemsTopOnly: topOnly,
    itemsNote: itemsNote(report),
  };
}

/** Paper the statement is laid out for (reporting.md § Paper choice). */
export type StatementPaper = "80mm" | "a4";

export const STATEMENT_PAPER_KEY = "mm.admin.salesStatementPaper";

type PaperStore = Pick<Storage, "getItem" | "setItem">;

function browserStore(): PaperStore | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/** The paper last picked on this PC; 80 mm when none, unknown, or storage is blocked. */
export function readStatementPaper(store: PaperStore | null = browserStore()): StatementPaper {
  try {
    return store?.getItem(STATEMENT_PAPER_KEY) === "a4" ? "a4" : "80mm";
  } catch {
    return "80mm";
  }
}

/** Remember the pick on this PC; a blocked / full storage is ignored (the pick still applies). */
export function saveStatementPaper(
  paper: StatementPaper,
  store: PaperStore | null = browserStore(),
): void {
  try {
    store?.setItem(STATEMENT_PAPER_KEY, paper);
  } catch {
    /* private window / blocked site data: nothing to remember */
  }
}

/** The page rule for the picked paper (rendered in a <style> while the preview is open). */
export function statementPageCss(paper: StatementPaper): string {
  return paper === "a4"
    ? "@media print { @page { size: A4; margin: 14mm; " +
        '@bottom-right { content: "Page " counter(page) " of " counter(pages); ' +
        "font: 9pt system-ui, sans-serif; color: #555; } } }"
    : "@media print { @page { size: auto; margin: 3mm; } }";
}
