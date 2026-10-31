import type { Promotion } from "@/lib/menuPromotion";

/** Preset kitchen note (kitchen-notes.md) — same shape on admin and POS. */
export type { KitchenNote } from "@/lib/pos/types";

export type TableRow = {
  id: string;
  code: string;
  name: string;
  display_name: string;
  capacity: number;
  status: string;
  sort_order: number;
  is_active: boolean;
};

export type Category = {
  id: string;
  name: string;
  slug: string;
  sort_order: number;
  is_active: boolean;
  image_url?: string | null;
};

export type MenuItem = {
  id: string;
  category: string;
  category_name: string;
  name: string;
  base_price: string;
  currency_code: string;
  is_veg: boolean | null;
  tax_profile_id?: string | null;
  tax_rate?: string;
  is_active: boolean;
  /** false = not available right now (sold out, no stock, not today…), still on the menu (item-availability.md). Missing → available. */
  is_available?: boolean;
  image_url?: string | null;
  variants: MenuItemVariant[];
  /**
   * Groups linked to the item, link order (modifiers.md). Only active groups with ≥1 active
   * option are listed. Missing on an older API → treat as [].
   */
  modifier_groups?: MenuItemModifierGroup[];
  /** Every linked group id in link order, incl. inactive/empty groups (admin PUT round-trip). */
  modifier_group_ids?: string[];
  /** Per-unit packing charge on parcel orders, ≥ 0 (packing-charge.md). Missing → "0.00". */
  packing_charge?: string;
  /** Quick bill short code (quick-bill.md § Short codes); "" = none. Missing on an older API. */
  short_code?: string;
  /** Cooking time on (service-speed.md § 2); false = drinks, ready snacks… Missing → on. */
  cooking_time?: boolean;
  /** The shop's own normal minutes (typed / imported), 1–180; null = learn from sales. */
  cook_minutes?: number | null;
  /** Minutes the kitchen screen and the report use (learned, else set); null = none yet. */
  normal_minutes?: number | null;
  normal_source?: "learned" | "set" | null;
  /** Kitchen-timed lines behind a learned normal (last 30 days). */
  learned_lines?: number;
  /** Promoted now (promote-item.md): the open promotion, else null. Missing on an older API. */
  promotion?: Promotion | null;
};

/** Modifier group as embedded on a menu item (POS shape). */
export type MenuItemModifierGroup = {
  id: string;
  name: string;
  min_select: number;
  max_select: number;
  options: { id: string; name: string; price: string }[];
};

/** `GET /catalog/modifier-groups/?include_inactive=1` row (modifiers.md § Catalog API). */
export type ModifierGroup = {
  id: string;
  name: string;
  /** 0 = optional; ≥1 = required. */
  min_select: number;
  /** ≥1 and ≥ min_select; 1 = single choice. */
  max_select: number;
  is_active: boolean;
  sort_order: number;
  options: ModifierOption[];
  created_at?: string;
  updated_at?: string;
};

export type ModifierOption = {
  id: string;
  group_id: string;
  name: string;
  /** Per unit, ≥ 0; "0.00" = free choice. */
  price: string;
  is_active: boolean;
  sort_order: number;
};

export type TaxProfile = {
  id: string;
  code: string;
  name: string;
  rate_percent: string;
  is_default: boolean;
  is_active: boolean;
};

export type MenuItemVariant = {
  id: string;
  name: string;
  price: string;
  currency_code?: string;
  is_active?: boolean;
  sort_order?: number;
  /** Part of the item's recipe one unit of this size uses (reporting.md § Item profit); default "1.000". */
  recipe_share?: string;
  /** Printed on the bill after the item, "Chicken Biriyani (Q)"; "" = the first letter. Missing on an older API. */
  short_name?: string;
};

export type StockItem = {
  id: string;
  name: string;
  sku: string;
  unit: string;
  qty_on_hand: string;
  reorder_level: string;
  cost_per_unit: string | null;
  currency_code: string;
  is_active: boolean;
  is_low_stock: boolean;
};

export type RecipeComponent = {
  id: string;
  menu_item: string;
  menu_item_name: string;
  stock_item: string;
  stock_item_name: string;
  stock_item_sku: string;
  /** inventory.md § Recipe per dish (2026-10-31); missing on an older API. */
  stock_item_unit?: string;
  stock_item_cost_per_unit?: string | null;
  stock_item_is_active?: boolean;
  qty_per_sale: string;
};

export type StockMovement = {
  id: string;
  stock_item: string;
  stock_item_name: string;
  stock_item_sku: string;
  stock_item_unit: string;
  kind: "receive" | "adjust" | "sale_deduct" | "waste" | string;
  qty_delta: string;
  qty_after: string;
  reason: string;
  request_id: string;
  created_at: string;
};
