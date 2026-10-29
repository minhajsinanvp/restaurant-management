/**
 * Admin → Menu → item drawer: the body of `POST /catalog/items/` and `PATCH /catalog/items/<id>/`.
 *
 * Never carries `cooking_time` / `cook_minutes`: since 2026-10-29 only Superadmin → shop → Cook
 * times changes them, and a shop save that would change one is refused whole (403
 * `managed_by_support`, service-speed.md § 2).
 */
import { packingChargeValue } from "@/lib/pos/packing";

export type MenuItemDraft = {
  categoryId: string;
  name: string;
  basePrice: string;
  /** The shop charges tax: send the item's tax profile ("" = the category / shop default). */
  taxOn: boolean;
  taxProfileId: string;
  /** Packing charge per unit as typed ("" = 0). */
  packing: string;
  shortCode: string;
};

export type MenuItemSaveBody = {
  category_id: string;
  name: string;
  base_price: string;
  tax_profile_id?: string | null;
  packing_charge: string;
  short_code: string;
};

export function menuItemSaveBody(d: MenuItemDraft): MenuItemSaveBody {
  return {
    category_id: d.categoryId,
    name: d.name.trim(),
    base_price: d.basePrice,
    ...(d.taxOn ? { tax_profile_id: d.taxProfileId || null } : {}),
    packing_charge: packingChargeValue(d.packing),
    short_code: d.shortCode.trim().toUpperCase(),
  };
}
