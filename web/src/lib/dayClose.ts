/** Day close (till session, X/Z report) types + helpers — docs/v2/types/day-close.md. */

import type { TillExpenseRow, TillExpenses } from "./expenses";
import { formatCurrency } from "./money";

export type CashMovement = {
  id: string;
  kind: "pay_in" | "pay_out";
  amount: string;
  reason: string;
  created_by: string;
  created_at: string;
};

export type CashSession = {
  id: string;
  branch: { id: string; code: string; name: string };
  terminal_label: string;
  business_date: string;
  status: "open" | "closed";
  currency_code: string;
  opened_by: string;
  opened_at: string;
  opening_float: string;
  closed_by: string;
  closed_at: string | null;
  counted_cash: string | null;
  denominations: Record<string, number>;
  expected_cash: string | null;
  variance: string | null;
  variance_approved_by: string;
  force_closed: boolean;
  force_close_reason: string;
  notes: string;
  movements: CashMovement[];
  z_report_id: string | null;
};

export type CurrentSessionMeta = {
  business_date_today: string;
  day_cutoff_hour: number;
  branch: { id: string; code: string; name: string };
};

export type OpenBill = { id: string; number: string; total: string; created_at: string };

type MethodTotals = Record<string, { amount: string; tips?: string; count: number }>;

export type DayReport = {
  kind: "x" | "z";
  number?: number;
  generated_at: string;
  timezone: string;
  currency_code: string;
  shop: { name: string; slug: string };
  branch: { id: string; code: string; name: string };
  session: {
    id: string;
    business_date: string;
    terminal_label: string;
    opened_at: string;
    opened_by: string;
    period_end: string;
  };
  sales: {
    bills: number;
    subtotal: string;
    discount_total: string;
    /** Bills with a bill or item discount (line-discounts.md). */
    discounted_bills: number;
    /** Σ percent / fixed item discounts. Missing on an older API / old Z report. */
    item_discount?: string;
    /** Σ complimentary (nc) line value. */
    no_charge?: string;
    /** Count of complimentary lines. */
    no_charge_lines?: number;
    service_charge_total: string;
    /** Σ packing_charge_amount of closed bills (packing-charge.md). Missing on an older API / Z. */
    packing?: string;
    tax_total: string;
    round_off_total: string;
    net_sales: string;
    tax_by_rate: { rate: string; taxable: string; cgst: string; sgst: string; igst: string; tax: string }[];
  };
  payments: MethodTotals;
  payments_total: string;
  refunds: MethodTotals;
  refunds_total: string;
  voids: { lines: number; quantity: string; value: string; cancelled_orders: number };
  cash: {
    opening_float: string;
    cash_sales: string;
    cash_tips: string;
    pay_ins: string;
    pay_outs: string;
    cash_refunds: string;
    /** Active cash expenses linked to this till (expenses.md § Day close effect); missing on older reports. */
    expenses_cash?: string;
    expected_cash: string | null;
  };
  /** Expenses of the till: cash (linked) + UPI in the window. Only when the API has expenses. */
  expenses?: TillExpenses;
  /** Active expense entries, oldest first (salary rows say "Salary", no staff name). */
  expense_rows?: TillExpenseRow[];
  cash_hidden?: boolean;
  cash_movements: { kind: string; amount: string; reason: string; by: string; at: string }[];
  open_bills_count: number;
  open_bills: OpenBill[];
  open_orders_count: number;
  close?: {
    closed_at: string;
    closed_by: string;
    counted_cash: string;
    denominations: Record<string, number>;
    expected_cash: string;
    variance: string;
    variance_approved_by: string;
    force_closed: boolean;
    force_close_reason: string;
    force_approved_by: string;
    notes: string;
  };
};

export type ZReportSummary = {
  id: string;
  number: number;
  business_date: string;
  branch: { id: string; code: string; name: string };
  /** Shop currency frozen with the Z report — format money with it. */
  currency_code: string;
  created_at: string;
  summary: {
    net_sales: string;
    bills: number;
    expected_cash: string;
    counted_cash: string;
    variance: string;
    closed_by: string;
    force_closed: boolean;
  };
};

export type ZReport = ZReportSummary & { snapshot: DayReport };

/** Money with the shop's currency (never a hardcoded symbol). */
export function money(amount: string | number | null | undefined, currency = "INR"): string {
  return formatCurrency(amount, currency);
}

/** Common Indian notes/coins for the denomination counter. */
export const DENOMINATIONS = ["2000", "500", "200", "100", "50", "20", "10", "5", "2", "1"];

export function denominationTotal(counts: Record<string, number>): number {
  return Object.entries(counts).reduce((sum, [face, n]) => sum + Number(face) * (n || 0), 0);
}
