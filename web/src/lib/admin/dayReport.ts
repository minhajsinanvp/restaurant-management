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
  /** Left out while the Shifts switch is off (plan-modules.md § Server gating map). */
  shifts_started?: number;
  shifts_open_now?: number;
  shift_hours?: string;
  open_orders: number;
  /** Left out while Tables is off. */
  occupied_tables?: number;
  /** Left out while Stock is off. */
  low_stock_count?: number;
  low_stock_sample?: string[];
  top_items: { name: string; quantity: string; revenue: string }[];
  /** Credit notes issued in the period, netted off sales (credit-notes.md). */
  credit_notes_count?: number;
  credit_notes_total?: string;
  credit_notes_tax_total?: string;
  refunds_by_method?: { cash: string; upi: string; card: string; none: string };
  net_sales_total?: string;
  net_tax_total?: string;
  /** 2026-10-24 "better reports" (reporting.md); missing on an older API. */
  avg_bill?: string;
  by_hour?: HourSales[];
  slow_items?: { menu_item_id: string; name: string; quantity: string; revenue: string }[];
  compare?: {
    date_from: string;
    date_to: string;
    closed_invoices: number;
    sales_total: string;
    avg_bill: string;
  };
};

export type HourSales = { hour: number; bills: number; sales: string };

/** % change from `before` to `now`, 1 decimal; null when there's nothing to compare with. */
export function percentChange(now: string | number, before: string | number): number | null {
  const a = Number(now);
  const b = Number(before);
  if (!Number.isFinite(a) || !Number.isFinite(b) || b === 0) return null;
  return Math.round(((a - b) / Math.abs(b)) * 1000) / 10;
}

/** "9 am", "12 pm", "11 pm" for an hour 0–23. */
export function hourLabel(hour: number): string {
  const h = ((hour % 24) + 24) % 24;
  const suffix = h < 12 ? "am" : "pm";
  const twelve = h % 12 === 0 ? 12 : h % 12;
  return `${twelve} ${suffix}`;
}

/** The hours worth showing: from the first to the last hour with a bill (whole day when none). */
export function activeHours(rows: readonly HourSales[]): HourSales[] {
  const used = rows.filter((r) => r.bills > 0).map((r) => r.hour);
  if (used.length === 0) return [...rows];
  const lo = Math.min(...used);
  const hi = Math.max(...used);
  return rows.filter((r) => r.hour >= lo && r.hour <= hi);
}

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
