/**
 * POS floor "Mine / All" switch and "My day" chip (docs/v2/types/staff-sales.md § UI).
 *
 * Mine keeps only tables and takeaways whose open order was taken by the signed-in user
 * (`Order.taken_by.id`), plus anything this device queued offline (always this user's own).
 * The switch only exists when the API records waiters: callers hide it otherwise.
 */

import type { MyDayReport } from "@/lib/admin/staffSales";
import { formatCurrency } from "@/lib/money";
import type { StaffRef } from "@/lib/staffRef";
import { tenantCurrency } from "@/lib/tenantLocale";

import { orderHasItems } from "./openTickets";
import type { FloorRow, Order } from "./types";

export type FloorView = "mine" | "all";

/** Per device (not per user): a waiter's own phone stays on Mine, the counter on All. */
export const FLOOR_VIEW_KEY = "meelmate.pos.floor_view";

export function loadFloorView(): FloorView {
  try {
    return window.localStorage.getItem(FLOOR_VIEW_KEY) === "mine" ? "mine" : "all";
  } catch {
    return "all";
  }
}

export function saveFloorView(view: FloorView): void {
  try {
    window.localStorage.setItem(FLOOR_VIEW_KEY, view);
  } catch {
    /* convenience only: the floor falls back to All next time */
  }
}

/**
 * `GET /orders/?active=1` split into takeaways (no table) and table orders. A takeaway with no
 * items is not listed (quick-bill.md § Leaving an empty bill).
 */
export function splitActiveOrders(orders: readonly Order[]): { takeaways: Order[]; tableOrders: Order[] } {
  const takeaways: Order[] = [];
  const tableOrders: Order[] = [];
  for (const o of orders) {
    if (o.table) tableOrders.push(o);
    else if (orderHasItems(o)) takeaways.push(o);
  }
  return { takeaways, tableOrders };
}

export function indexOrders(orders: readonly Order[]): Map<string, Order> {
  return new Map(orders.map((o) => [o.id, o]));
}

/** True only when the order's recorded `taken_by` is this user (null / missing → false). */
export function takenByUser(
  order: { taken_by?: StaffRef | null } | null | undefined,
  userId: string | null | undefined,
): boolean {
  return Boolean(userId && order?.taken_by?.id && order.taken_by.id === userId);
}

export function mineTakeaways(orders: readonly Order[], userId: string | null | undefined): Order[] {
  return orders.filter((o) => takenByUser(o, userId));
}

/**
 * Tables whose open order (`current_order_id`, also on a linked table) was taken by this
 * user, tables this device queued offline, and free tables (so a waiter can seat new guests
 * without leaving Mine). Other people's, reserved and blocked tables drop out.
 */
export function mineFloorRows(
  rows: readonly FloorRow[],
  ordersById: ReadonlyMap<string, Order>,
  userId: string | null | undefined,
  pendingTableIds: ReadonlySet<string> = new Set(),
): FloorRow[] {
  return rows.filter(
    (row) =>
      pendingTableIds.has(row.table.id) ||
      (!row.current_order_id && row.table.status === "free") ||
      (!!row.current_order_id && takenByUser(ordersById.get(row.current_order_id), userId)),
  );
}

/** "3 orders · ₹1,240.00": the caller's orders taken today and the sales on their bills. */
export function myDayText(day: Pick<MyDayReport, "currency_code" | "row">): string {
  const n = Number(day.row.orders) || 0;
  return `${n} ${n === 1 ? "order" : "orders"} · ${formatCurrency(day.row.sales_total, day.currency_code || tenantCurrency())}`;
}
