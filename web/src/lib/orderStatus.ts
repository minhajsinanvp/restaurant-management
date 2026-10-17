/**
 * Order lifecycle groups, shared by POS and KDS. Mirrors backend `Order.CLOSED_STATUSES` /
 * `ACTIVE_ORDER_STATUSES` (docs/v2/types/orders.md, table-moves.md). Every "is this order
 * closed / still editable?" check goes through here, so a new closed status (e.g. `merged`)
 * is handled everywhere at once.
 */

/** Billed, cancelled, or merged into another order: read-only on every surface. */
export const ORDER_CLOSED_STATUSES = ["billed", "cancelled", "merged"] as const;

/** On the floor: can take items, be billed, moved or merged. */
export const ORDER_ACTIVE_STATUSES = ["open", "in_kitchen", "ready", "served"] as const;

const CLOSED: ReadonlySet<string> = new Set(ORDER_CLOSED_STATUSES);
const ACTIVE: ReadonlySet<string> = new Set(ORDER_ACTIVE_STATUSES);

export function isOrderClosed(status: string | null | undefined): boolean {
  return CLOSED.has(status ?? "");
}

/** Unknown statuses are not active (never offer moves on something we don't understand). */
export function isOrderActive(status: string | null | undefined): boolean {
  return ACTIVE.has(status ?? "");
}

export function isOrderMerged(status: string | null | undefined): boolean {
  return status === "merged";
}

/** Target order id of a merged order (`merged_into`, or `merged_into_id` if spelled so). */
export function mergedIntoId(order: {
  merged_into?: string | null;
  merged_into_id?: string | null;
}): string | null {
  return order.merged_into || order.merged_into_id || null;
}
