/**
 * Available / not available (docs/v2/types/item-availability.md). Pure helpers shared by
 * Admin → Menu and the POS menu grid.
 */
import { ApiError } from "@/lib/apiCore";

/** Server error code when a not-available or removed item is added (§ Ordering guard). */
export const ITEM_UNAVAILABLE = "item_unavailable";

type HasAvailability = { id: string; is_available?: boolean };

/** Missing flag (older API / cached menu) = available. */
export function isUnavailable(item: { is_available?: boolean }): boolean {
  return item.is_available === false;
}

/** Copy of `items` with every id in `ids` set to `isAvailable` (same object when unchanged). */
export function applyAvailability<T extends HasAvailability>(
  items: T[],
  ids: Iterable<string>,
  isAvailable: boolean,
): T[] {
  const wanted = new Set(ids);
  return items.map((item) =>
    wanted.has(item.id) && item.is_available !== isAvailable ? { ...item, is_available: isAvailable } : item,
  );
}

export type AvailabilityFilter = "all" | "available" | "unavailable";

export function matchesAvailability(item: { is_available?: boolean }, filter: AvailabilityFilter): boolean {
  if (filter === "available") return !isUnavailable(item);
  if (filter === "unavailable") return isUnavailable(item);
  return true;
}

export function availabilityCounts(items: { is_available?: boolean }[]): { available: number; unavailable: number } {
  let unavailable = 0;
  for (const item of items) if (isUnavailable(item)) unavailable += 1;
  return { available: items.length - unavailable, unavailable };
}

/** Menu item id from a `item_unavailable` error (the POS menu was stale), else null. */
export function unavailableItemId(err: unknown): string | null {
  if (!(err instanceof ApiError) || err.code !== ITEM_UNAVAILABLE) return null;
  const details = err.details as { menu_item_id?: unknown } | null;
  return typeof details?.menu_item_id === "string" ? details.menu_item_id : null;
}
