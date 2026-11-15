/** Shared day-report types/helpers — docs/v2/types/reporting.md */

import type { DayReportExpenses } from "@/lib/expenses";
import { addMoney, formatCurrency } from "@/lib/money";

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
  /** Up to 10 by quantity (one row per printed name, so each size is its own row). */
  top_items: ItemSales[];
  /** Credit notes issued in the period, netted off sales (credit-notes.md). */
  credit_notes_count?: number;
  credit_notes_total?: string;
  credit_notes_tax_total?: string;
  refunds_by_method?: { cash: string; upi: string; card: string; none: string };
  net_sales_total?: string;
  net_tax_total?: string;
  /** Expenses book (expenses.md § Day report): only while the Expenses switch is on. */
  expenses?: DayReportExpenses;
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
  /** 2026-10-30 Reports fact cards (reporting.md); missing on an older API. */
  top_items_by_revenue?: ItemSales[];
  /** Every closed-bill line in range: the base for "share of plates / sales". */
  items_sold?: { quantity: string; revenue: string };
  /** Active menu items with 0 sold (slow_items lists at most 10 of them). */
  unsold_items_count?: number;
  /** 2026-11-15 printed sales statement (reporting.md § Print); missing on an older API. */
  shop_name?: string;
  /** Bill discounts + item adjustments of the closed bills in range. */
  discount_total?: string;
  /** Every sold row (each size its own row), most money first, at most 500. */
  item_sales?: ItemSales[];
};

export type ItemSales = { name: string; quantity: string; revenue: string };

export type HourSales = { hour: number; bills: number; sales: string };

/** Share of `part` in `whole`, in %; null when the whole is 0. */
export function sharePct(part: string | number, whole: string | number): number | null {
  const p = Number(part);
  const w = Number(whole);
  if (!Number.isFinite(p) || !Number.isFinite(w) || w <= 0) return null;
  return (p / w) * 100;
}

/** "28%", "<1%" for a little above nothing, "" when there is no whole to compare with. */
export function shareLabel(pct: number | null): string {
  if (pct === null) return "";
  if (pct > 0 && pct < 0.5) return "<1%";
  return `${Math.round(pct)}%`;
}

/** A quantity without trailing zeros: "7.000" → "7", "1.500" → "1.5". */
export function qtyLabel(quantity: string | number): string {
  const n = Number(quantity);
  return (Number.isFinite(n) ? n : 0).toLocaleString("en-IN", { maximumFractionDigits: 3 });
}

/** "1 plate", "7 plates". */
export function platesLabel(quantity: string | number): string {
  return `${qtyLabel(quantity)} ${Number(quantity) === 1 ? "plate" : "plates"}`;
}

/** Item money the shares are taken of: every line in range, or the sales total on an older API. */
export function itemSalesBase(report: DayReport): string {
  return report.items_sold?.revenue ?? report.sales_total;
}

/** Best sellers, most money first: the server's list, or top_items re-sorted on an older API. */
export function bestByMoney(report: DayReport): ItemSales[] {
  if (report.top_items_by_revenue) return report.top_items_by_revenue;
  return [...report.top_items].sort(
    (a, b) => Number(b.revenue) - Number(a.revenue) || Number(b.quantity) - Number(a.quantity),
  );
}

export type ManyPlates = {
  items: ItemSales[];
  plates: number;
  /** Their money, exact (addMoney). */
  revenue: string;
  /** Their share of every plate sold / of item money, in %. */
  platesPct: number;
  moneyPct: number;
};

/**
 * "Many plates, little money": up to 3 of the most-ordered rows whose share of plates is at
 * least 5% and at least twice their share of money (cheap drinks, sides). Null when none, or on
 * an older API without `items_sold`.
 */
export function manyPlatesLittleMoney(report: DayReport): ManyPlates | null {
  const sold = report.items_sold;
  if (!sold) return null;
  const allPlates = Number(sold.quantity);
  const allMoney = Number(sold.revenue);
  if (!(allPlates > 0) || !(allMoney > 0)) return null;
  const items = report.top_items
    .filter((it) => {
      const plates = Number(it.quantity) / allPlates;
      return plates >= 0.05 && plates >= 2 * (Number(it.revenue) / allMoney);
    })
    .slice(0, 3);
  if (items.length === 0) return null;
  const plates = items.reduce((s, it) => s + Number(it.quantity), 0);
  const revenue = addMoney(...items.map((it) => it.revenue));
  return {
    items,
    plates,
    revenue,
    platesPct: (plates / allPlates) * 100,
    moneyPct: (Number(revenue) / allMoney) * 100,
  };
}

/** Never-sold items (the count may pass the 10 listed rows) and the low sellers above 0. */
export function notSelling(report: DayReport): {
  count: number;
  names: string[];
  more: number;
  low: ItemSales[];
} {
  const rows = report.slow_items ?? [];
  const names = rows.filter((r) => Number(r.quantity) === 0).map((r) => r.name);
  const count = Math.max(report.unsold_items_count ?? names.length, names.length);
  return { count, names, more: count - names.length, low: rows.filter((r) => Number(r.quantity) > 0) };
}

/** Days in the report's period (1 for a single day). */
export function periodDays(report: Pick<DayReport, "date_from" | "date_to">): number {
  const from = Date.parse(`${report.date_from}T00:00:00Z`);
  const to = Date.parse(`${report.date_to}T00:00:00Z`);
  if (!Number.isFinite(from) || !Number.isFinite(to)) return 1;
  return Math.round((to - from) / 86_400_000) + 1;
}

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

/**
 * The hours worth showing: from the first to the last hour with a bill (whole day when none),
 * widened to at least `minHours` with quiet hours on both sides (later first) so a short day
 * still reads as part of the day. Works on the rows' order, not the clock: the server sends them
 * in business-day order (5 am → 4 am, business-day.md), so 11 pm and 12:30 am sit side by side.
 */
export function activeHours(rows: readonly HourSales[], minHours = 6): HourSales[] {
  const used = rows.map((r, i) => (r.bills > 0 ? i : -1)).filter((i) => i >= 0);
  if (used.length === 0) return [...rows];
  let lo = Math.min(...used);
  let hi = Math.max(...used);
  const last = rows.length - 1;
  while (hi - lo + 1 < minHours && (lo > 0 || hi < last)) {
    if (hi < last) hi += 1;
    if (hi - lo + 1 < minHours && lo > 0) lo -= 1;
  }
  return rows.slice(lo, hi + 1);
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
