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

/* --- Print on bill printer (reporting.md § Print on bill printer, print app 1.3.0) --------- */

export type StatementPrintBody = {
  shop_name: string;
  branch_name: string;
  period_lines: string[];
  printed_at: string;
  sections: { heading: string; rows: { label: string; value: string; strong: boolean }[] }[];
  items_heading: string;
  items: { name: string; qty: string; amount: string }[];
  items_note: string;
  items_top_only: boolean;
};

export type StatementPrintResult = {
  status: "queued" | "browser";
  reason: null | "printers_off" | "no_bill_printer" | "print_app_too_old" | string;
  job_id: string | null;
  min_print_app?: string;
};

/** The same sheet the 80 mm preview shows, as `POST /reporting/statement/print/` wants it. */
export function statementPrintBody(s: SalesStatement): StatementPrintBody {
  const rows = (list: StatementRow[]) =>
    list.map((r) => ({ label: r.label, value: r.value, strong: !!r.strong }));
  return {
    shop_name: s.shopName || "Sales statement",
    branch_name: s.branchName,
    period_lines: s.period.oneDay ? [s.period.from] : [`From ${s.period.from}`, `To ${s.period.to}`],
    printed_at: s.printedAt,
    sections: [
      { heading: "Sales", rows: rows(s.sales) },
      { heading: "Money received", rows: rows(s.money) },
    ],
    items_heading: "Items sold",
    items: s.items.map((i) => ({ name: i.name, qty: i.qty, amount: i.amount })),
    items_note: s.itemsNote,
    items_top_only: s.itemsTopOnly,
  };
}

/** One line for the screen after "Print on bill printer". */
export function statementPrintMessage(r: StatementPrintResult): { tone: "ok" | "warn"; text: string } {
  if (r.status === "queued") return { tone: "ok", text: "Sent to the bill printer." };
  const need = r.min_print_app || "1.3.0";
  switch (r.reason) {
    case "print_app_too_old":
      return {
        tone: "warn",
        text: `The bill printer's print app is older than ${need}. Update MeelMate Print, or use Print now and pick the printer in the print window.`,
      };
    case "no_bill_printer":
      return { tone: "warn", text: "No print app is set up for bills here. Use Print now instead." };
    case "printers_off":
      return { tone: "warn", text: "Printers are switched off for this shop. Use Print now instead." };
    default:
      return { tone: "warn", text: "Could not send it to the bill printer. Use Print now instead." };
  }
}
