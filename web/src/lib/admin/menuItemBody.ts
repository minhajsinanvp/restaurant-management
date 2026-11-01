/**
 * Admin → Menu → item drawer: the body of `POST /catalog/items/` and `PATCH /catalog/items/<id>/`.
 *
 * Never carries `cooking_time` / `cook_minutes`: since 2026-10-29 only Superadmin → shop → Cook
 * times changes them, and a shop save that would change one is refused whole (403
 * `managed_by_support`, service-speed.md § 2).
 *
 * Price: One price sends `base_price`; Sizes sends `variants` and no base price (itemSizes.ts,
 * catalog.md § Sizes on the item form).
 */
import { sizesSaveBody, type PriceMode, type SizeRow, type SizeSaveRow } from "@/lib/admin/itemSizes";
import { packingChargeValue } from "@/lib/pos/packing";

export type MenuItemDraft = {
  categoryId: string;
  name: string;
  basePrice: string;
  /** One price (default) or Sizes. */
  priceMode?: PriceMode;
  /** The size rows (Sizes only). */
  sizes?: SizeRow[];
  /** The item being edited has sizes now: One price then removes them (`variants: []`). */
  hadSizes?: boolean;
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
  base_price?: string;
  variants?: SizeSaveRow[];
  tax_profile_id?: string | null;
  packing_charge: string;
  short_code: string;
};

export function menuItemSaveBody(d: MenuItemDraft): MenuItemSaveBody {
  const price =
    d.priceMode === "sizes"
      ? { variants: sizesSaveBody(d.sizes ?? []) }
      : { base_price: d.basePrice, ...(d.hadSizes ? { variants: [] } : {}) };
  return {
    category_id: d.categoryId,
    name: d.name.trim(),
    ...price,
    ...(d.taxOn ? { tax_profile_id: d.taxProfileId || null } : {}),
    packing_charge: packingChargeValue(d.packing),
    short_code: d.shortCode.trim().toUpperCase(),
  };
}
