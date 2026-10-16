/** Shared day-report types/helpers — docs/v2/types/reporting.md */

import { formatCurrency } from "@/lib/money";

export type DayReport = {
  date: string;
  date_from: string;
  date_to: string;
  timezone: string;
  currency_code: string;
  branch: { id: string; code: string; name: string } | null;
  branch_scope: "all" | "branch";
  closed_invoices: number;
  sales_total: string;
  tax_total: string;
  subtotal: string;
  payments_by_method: { cash: string; upi: string; card: string };
  payments_total: string;
  tips_total: string;
  voids_count: number;
  voids_qty: string;
  shifts_started: number;
  shifts_open_now: number;
  shift_hours: string;
  open_orders: number;
  occupied_tables: number;
  low_stock_count: number;
  low_stock_sample: string[];
  top_items: { name: string; quantity: string; revenue: string }[];
  /** Credit notes issued in the period, netted off sales (credit-notes.md). */
  credit_notes_count?: number;
  credit_notes_total?: string;
  credit_notes_tax_total?: string;
  refunds_by_method?: { cash: string; upi: string; card: string; none: string };
  net_sales_total?: string;
  net_tax_total?: string;
};

export function formatMoney(code: string, amount: string) {
  return formatCurrency(amount, code);
}

export function reportPeriodLabel(report: DayReport): string {
  const days =
    report.date_from === report.date_to
      ? report.date_from
      : `${report.date_from} → ${report.date_to}`;
  if (report.branch_scope === "branch" && report.branch) {
    return `${days} · ${report.branch.name}`;
  }
  return `${days} · all shops`;
}
