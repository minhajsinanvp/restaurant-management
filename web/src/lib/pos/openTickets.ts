/**
 * Open tickets on Quick bill for a shop without tables (quick-bill.md § Open tickets and the
 * name menu): orders still open with **no bill yet** — Open as ticket, Fix on ticket after a
 * discard, takeaways started as a ticket. A printed bill waiting for payment is in Unpaid bills,
 * so it is left out here (nothing shows twice).
 */
import type { Order } from "@/lib/pos/types";
import { staffRefName } from "@/lib/staffRef";

/** Statuses `GET /orders/?active=1` may still return that are not open any more. */
const CLOSED = new Set(["billed", "cancelled", "merged"]);

/** No bill on the order and none on any of its lines (a split bill counts as billed). */
export function orderHasNoBill(order: Pick<Order, "invoice" | "lines">): boolean {
  if (order.invoice) return false;
  return !order.lines.some((l) => l.status !== "void" && l.invoice);
}

/** The open orders without a bill, newest first (like Unpaid bills). */
export function openTicketsWithoutBill(orders: readonly Order[]): Order[] {
  return orders
    .filter((o) => !CLOSED.has(o.status) && orderHasNoBill(o))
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
