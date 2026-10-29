/**
 * Open orders (quick-bill.md § Open orders screen, which replaced § Open tickets' drop-down):
 * orders still open with **no bill yet** and at least one item — tables, Open as ticket, Fix on
 * ticket after a discard, takeaways started as a ticket. A printed bill waiting for payment is in Unpaid bills,
 * so it is left out here (nothing shows twice). Same rule as the server's `GET /orders/open/`.
 *
 * The **Open orders N** button in Quick bill's and the Floor's top bars counts them from
 * `GET /orders/?active=1` (`openOrdersCount`); the screen itself is `/pos/open`.
 */
import { isLateBill } from "@/lib/pos/billAge";
import type { Order } from "@/lib/pos/types";
import { staffRefName } from "@/lib/staffRef";

/** Statuses `GET /orders/?active=1` may still return that are not open any more. */
const CLOSED = new Set(["billed", "cancelled", "merged"]);

/** No bill on the order and none on any of its lines (a split bill counts as billed). */
export function orderHasNoBill(order: Pick<Order, "invoice" | "lines">): boolean {
  if (order.invoice) return false;
  return !order.lines.some((l) => l.status !== "void" && l.invoice);
}

/**
 * At least one item on the ticket (a non-void line). An order with nothing on it is not an open
 * order (quick-bill.md § Leaving an empty bill): never listed, counted or shown on the strip.
 */
export function orderHasItems(order: Pick<Order, "lines">): boolean {
  return order.lines.some((l) => l.status !== "void");
}

/** The open orders without a bill, newest first (like Unpaid bills). */
export function openTicketsWithoutBill(orders: readonly Order[]): Order[] {
  return orders
    .filter((o) => !CLOSED.has(o.status) && orderHasNoBill(o) && orderHasItems(o))
    .sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
}

/** Items on the ticket (void lines left out): "3 items", "1 item", "No items". */
export function openTicketItems(order: Pick<Order, "lines">): string {
  const n = order.lines
    .filter((l) => l.status !== "void")
    .reduce((sum, l) => sum + (Number(l.quantity) || 0), 0);
  if (n === 0) return "No items";
  const shown = Number.isInteger(n) ? String(n) : String(Math.round(n * 1000) / 1000);
  return `${shown} item${n === 1 ? "" : "s"}`;
}

/** "Token 14 · Counter", else the label ("Takeaway", "T4"), else the order number. */
export function openTicketTitle(order: Pick<Order, "token_label" | "token_number" | "table_label" | "number">): string {
  const token = order.token_label || (order.token_number ? `Token ${order.token_number}` : "");
  const label = order.table_label || "";
  if (token && label) return `${token} · ${label}`;
  return token || label || order.number;
}

/** Who took it, for the row's second line ("Anu"), or null. */
export function openTicketTakenBy(order: Pick<Order, "taken_by">): string | null {
  return staffRefName(order.taken_by);
}

/** Opened 30 min or more ago (Unpaid bills' rule); no `created_at` (older API) → not late. */
export function isOpenOrderLate(order: Pick<Order, "created_at">, now: number): boolean {
  return !!order.created_at && isLateBill(order.created_at, now);
}

export type OpenOrdersCount = { count: number; late: number };

export const NO_OPEN_ORDERS: OpenOrdersCount = { count: 0, late: 0 };

/** The button's numbers: open orders without a bill, and how many of them are late. */
export function openOrdersCount(orders: readonly Order[], now: number): OpenOrdersCount {
  const open = orders.filter((o) => !CLOSED.has(o.status) && orderHasNoBill(o) && orderHasItems(o));
  return { count: open.length, late: open.filter((o) => isOpenOrderLate(o, now)).length };
}

/** Which page opened the Open orders screen (its Back goes there). */
export type OpenOrdersFrom = "counter" | "floor";

export function openOrdersHref(from: OpenOrdersFrom): string {
  return `/pos/open?from=${from}`;
}

/**
 * Back from `/pos/open`: the page in `?from=`, else where this device's POS opens
 * (`posHomePath`'s answer, passed in as `home`). Never the Floor while Tables is off
 * (`hasTables` false), and null when Open orders is itself the POS home (no Back button).
 */
export function openOrdersBack(
  from: string | null | undefined,
  home: "/pos/counter" | "/pos/floor" | "/pos/open",
  hasTables: boolean | null = null,
): { href: "/pos/counter" | "/pos/floor"; label: string } | null {
  const picked = from === "counter" ? "/pos/counter" : from === "floor" && hasTables !== false ? "/pos/floor" : home;
  if (picked === "/pos/open") return null;
  return { href: picked, label: picked === "/pos/counter" ? "Back to Quick bill" : "Back to floor" };
}
