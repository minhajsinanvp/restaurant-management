/**
 * Promote an item (docs/v2/types/promote-item.md). Pure helpers shared by Admin → Menu, the
 * POS menu (Counter and the ticket) and Reports.
 */
import { formatTime } from "@/lib/datetime";
import { isUnavailable } from "@/lib/menuAvailability";
import type { StaffRef } from "@/lib/staffRef";

/** The open promotion on a menu item (`MenuItem.promotion`). */
export type Promotion = {
  id: string;
  started_at: string;
  /** The shop's next day end after `started_at` (05:00, day-close.md). */
  ends_at: string;
  started_by: StaffRef | null;
};

/** `POST /catalog/items/<id>/promote/` answer. */
export type PromoteResult = { menu_item_id: string; promotion: Promotion | null };

/** One row of `GET /catalog/items/promoted/` (on now, menu order; may be a not-available item). */
export type PromotedRow = { menu_item_id: string; promotion: Promotion };

/** The shop's day end (`cashdesk.services.DAY_CUTOFF_HOUR`): a promotion ends by itself then. */
export const DAY_END_HOUR = 5;

export function promotePath(itemId: string): string {
  return `/catalog/items/${encodeURIComponent(itemId)}/promote/`;
}

/** On now by the device clock, so a menu cached past the day end stops showing it. */
export function isPromotionOn(
  promotion: Pick<Promotion, "ends_at"> | null | undefined,
  now: number = Date.now(),
): boolean {
  if (!promotion?.ends_at) return false;
  const ends = Date.parse(promotion.ends_at);
  return Number.isFinite(ends) && ends > now;
}

/** Shown as promoted on the POS: on now and available ("Not available" wins). */
export function isPromoted(
  item: { promotion?: Pick<Promotion, "ends_at"> | null; is_available?: boolean },
  now: number = Date.now(),
): boolean {
  return isPromotionOn(item.promotion, now) && !isUnavailable(item);
}

/** "5:00 am" in the device's 12-hour style (the hour is the shop's, no timezone maths). */
export function dayEndLabel(): string {
  const at = new Date(Date.UTC(2000, 0, 1, DAY_END_HOUR, 0)).toISOString();
  return formatTime(at, `${DAY_END_HOUR}:00 am`, { timeZone: "UTC" });
}

/** "3:10 pm" / "5:00 am" in the shop's timezone. */
export function promotionTimes(promotion: Pick<Promotion, "started_at" | "ends_at">): {
  since: string;
  ends: string;
} {
  return { since: formatTime(promotion.started_at, ""), ends: formatTime(promotion.ends_at, "") };
}

/** Admin card line: "Since 3:10 pm · ends 5:00 am". */
export function promotionSinceLine(promotion: Pick<Promotion, "started_at" | "ends_at">): string {
  const t = promotionTimes(promotion);
  return `Since ${t.since} · ends ${t.ends}`;
}

/**
 * Text under the POS sheet's Promote this item switch. `promotion` null while switched off,
 * or while switching on (the server's times aren't known yet).
 */
export function promoteSwitchHint(on: boolean, promotion: Pick<Promotion, "started_at" | "ends_at"> | null): string {
  if (!on) return `Waiters will see PROMOTED on it until the day ends (${dayEndLabel()}).`;
  if (!promotion) return `Waiters see PROMOTED on it · ends by itself at ${dayEndLabel()}`;
  const t = promotionTimes(promotion);
  return `Waiters see PROMOTED on it · since ${t.since} · ends by itself at ${t.ends}`;
}

/** Status line after a switch: "Fish curry is promoted until 5:00 am." */
export function promoteNote(name: string, promotion: Pick<Promotion, "ends_at"> | null): string {
  if (!promotion) return `${name} is no longer promoted.`;
  return `${name} is promoted until ${formatTime(promotion.ends_at, dayEndLabel())}.`;
}

/**
 * Stand-in while the server saves a switch-on, so the tile / card changes at once. Its id is ""
 * (no times to show yet); the server's answer replaces it, a failure puts the old state back.
 */
export function pendingPromotion(now: number = Date.now()): Promotion {
  return {
    id: "",
    started_at: new Date(now).toISOString(),
    ends_at: new Date(now + 60 * 60_000).toISOString(),
    started_by: null,
  };
}

/** Copy of `items` with `promotion` set on `id` (same object when unchanged). */
export function applyPromotion<T extends { id: string; promotion?: Promotion | null }>(
  items: T[],
  id: string,
  promotion: Promotion | null,
): T[] {
  return items.map((item) => (item.id === id && (item.promotion ?? null) !== promotion ? { ...item, promotion } : item));
}

/** `menu_item_id → Promotion` from the promoted list (the device clock is checked when shown). */
export function promotionMap(rows: readonly PromotedRow[]): Map<string, Promotion> {
  const map = new Map<string, Promotion>();
  for (const row of rows) {
    if (row?.menu_item_id && row.promotion) map.set(row.menu_item_id, row.promotion);
  }
  return map;
}
