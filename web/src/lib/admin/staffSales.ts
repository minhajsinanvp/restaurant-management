/**
 * Staff sales report (waiter-wise orders & money): docs/v2/types/staff-sales.md.
 *
 * Sales belong to the person who took the order; money collected belongs to the person who
 * recorded the payment. `user: null` is the "Not recorded" row (activity from before the
 * change). Money is a 2-decimal string, like the day report (reporting.md).
 */

import type { ApiFn } from "@/lib/bills";
import { moneyUnits, unitsToMoney } from "@/lib/money";
import { NOT_RECORDED_LABEL, type StaffRef } from "@/lib/staffRef";

export type StaffSalesUser = StaffRef & { is_active: boolean };

export type StaffCollected = { cash: string; upi: string; card: string };

export type StaffSalesRow = {
  user: StaffSalesUser | null;
  /** Orders taken in range (not merged / cancelled). */
  orders: number;
  cancelled_orders: number;
  /** Closed bills in range whose `taken_by` is this person. */
  bills: number;
  sales_total: string;
  /** sales_total / bills ("0.00" when no bills). */
  avg_bill: string;
  /** Tips on this person's bills. */
  tips: string;
  /** Payments this person recorded, by method. */
  collected: StaffCollected;
  collected_total: string;
};

export type StaffSalesTotals = {
  orders: number;
  cancelled_orders: number;
  bills: number;
  sales_total: string;
  tips: string;
  collected: StaffCollected;
  collected_total: string;
};

export type StaffSalesReport = {
  date_from: string;
  date_to: string;
  timezone: string;
  currency_code: string;
  branch: { id: string; code: string; name: string } | null;
  branch_scope: "all" | "branch";
  rows: StaffSalesRow[];
  totals: StaffSalesTotals;
};

/** `GET /reporting/staff/me/`: today (shop timezone), all branches, the caller's own row. */
export type MyDayReport = { date: string; currency_code: string; row: StaffSalesRow };

/** `GET /reporting/staff/?<query>` where the query is the day report's (date / from / to / branch). */
export function fetchStaffSales(api: ApiFn, query: string): Promise<StaffSalesReport> {
  return api<StaffSalesReport>(`/reporting/staff/${query ? `?${query}` : ""}`);
}

/** The row's name: username, or "Not recorded" for the null-user row. */
export function staffRowName(row: Pick<StaffSalesRow, "user">): string {
  return row.user?.username?.trim() || NOT_RECORDED_LABEL;
}

/** Server order (sales desc, then username) for people; the "Not recorded" row always last. */
export function orderStaffRows(rows: readonly StaffSalesRow[]): StaffSalesRow[] {
  return [...rows.filter((r) => r.user), ...rows.filter((r) => !r.user)];
}

/** sales / bills rounded to 2 decimals as a money string; "0.00" with no bills. */
export function avgBill(sales: string, bills: number): string {
  if (!bills || bills <= 0) return "0.00";
  const cents = Math.round(moneyUnits(sales) / bills / 100);
  return unitsToMoney(cents * 100, 2);
}

/** True when the staff report covers the same period and branch as the day report. */
export function staffReportMatches(
  staff: Pick<StaffSalesReport, "date_from" | "date_to" | "branch_scope" | "branch">,
  day: Pick<StaffSalesReport, "date_from" | "date_to" | "branch_scope" | "branch">,
): boolean {
  return (
    staff.date_from === day.date_from &&
    staff.date_to === day.date_to &&
    staff.branch_scope === day.branch_scope &&
    (staff.branch?.id ?? null) === (day.branch?.id ?? null)
  );
}

export const STAFF_CSV_HEADER = [
  "staff",
  "role",
  "active",
  "orders",
  "cancelled_orders",
  "bills",
  "sales_total",
  "avg_bill",
  "tips",
  "cash",
  "upi",
  "card",
  "collected_total",
] as const;

/** CSV rows (header, one per person, "Not recorded" last, then TOTAL) for the report download. */
export function staffSalesCsvRows(report: StaffSalesReport): (string | number)[][] {
  const t = report.totals;
  return [
    [...STAFF_CSV_HEADER],
    ...orderStaffRows(report.rows).map((row) => [
      staffRowName(row),
      row.user?.role ?? "",
      row.user ? (row.user.is_active ? "yes" : "no") : "",
      row.orders,
      row.cancelled_orders,
      row.bills,
      row.sales_total,
      row.avg_bill,
      row.tips,
      row.collected.cash,
      row.collected.upi,
      row.collected.card,
      row.collected_total,
    ]),
    [
      "TOTAL",
      "",
      "",
      t.orders,
      t.cancelled_orders,
      t.bills,
      t.sales_total,
      avgBill(t.sales_total, t.bills),
      t.tips,
      t.collected.cash,
      t.collected.upi,
      t.collected.card,
      t.collected_total,
    ],
  ];
}
