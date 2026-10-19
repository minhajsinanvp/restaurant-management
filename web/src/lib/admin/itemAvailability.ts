/** Bulk available / not available — docs/v2/types/item-availability.md § Bulk. */
import { api } from "./api";

/** Exactly one scope per call. */
export type AvailabilityScope = { item_ids: string[] } | { category_id: string } | { all: true };

export type AvailabilityResult = {
  is_available: boolean;
  /** Every active item in scope. */
  item_ids: string[];
  /** The ones that actually flipped. */
  changed_ids: string[];
  updated: number;
};

export function setItemsAvailability(isAvailable: boolean, scope: AvailabilityScope) {
  return api<AvailabilityResult>("/catalog/items/availability/", {
    method: "POST",
    body: { is_available: isAvailable, ...scope },
  });
}
