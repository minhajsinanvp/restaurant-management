import type { LineModifier } from "@/lib/lineModifiers";
import type { Promotion } from "@/lib/menuPromotion";
import type { StaffRef } from "@/lib/staffRef";

export type FloorRow = {
  table: {
    id: string;
    code: string;
    name: string;
    display_name: string;
    capacity: number;
    status: "free" | "occupied" | "reserved" | "blocked";
  };
  /** On a linked table (`is_linked`), the order it is joined into (table-moves.md). */
  current_order_id: string | null;
  current_order_number: string | null;
  /** Other table codes on the same order ("T4"); [] or missing when not joined (older API). */
  joined_with?: string[];
  /** This table is a linked (not primary) table of `current_order_id`. */
  is_linked?: boolean;
};

export type CatalogCategory = {
  id: string;
  name: string;
  sort_order?: number;
  image_url?: string | null;
};

/** One choice in a modifier group (modifiers.md). `price` is per unit; "0.00" = free. */
export type MenuModifierOption = { id: string; name: string; price: string };

/**
 * A modifier group on a menu item, in the item's link order. `min_select` 0 = optional,
 * ≥1 = required; `max_select` 1 = single choice (radio).
 */
export type MenuModifierGroup = {
  id: string;
  name: string;
  min_select: number;
  max_select: number;
  options: MenuModifierOption[];
};

export type MenuItem = {
  id: string;
  name: string;
  /** Category id — scopes kitchen-note presets (kitchen-notes.md). Missing on an old cached menu. */
  category?: string;
  category_name: string;
  base_price: string;
  currency_code: string;
  is_veg: boolean | null;
  /** false = not available (sold out, no stock, not today…): shown, not addable (item-availability.md). Missing (old cache) → available. */
  is_available?: boolean;
  image_url?: string | null;
  variants: { id: string; name: string; price: string }[];
  /** Active groups with ≥1 active option. Missing on an older API or cached menu → treat as []. */
  modifier_groups?: MenuModifierGroup[];
  /** Per-unit packing charge on parcel orders (packing-charge.md), e.g. "5.00". Missing → "0.00". */
  packing_charge?: string;
  /** Quick bill short code (quick-bill.md § Short codes); "" = none. Missing on an older API. */
  short_code?: string;
  /** Combined GST % the bill will charge (item profile, else shop default), e.g. "5.00". */
  tax_rate?: string;
  /**
   * Promoted now (promote-item.md): the open promotion, else null. Missing on an older API.
   * Shown only while `ends_at` is ahead of the device clock and the item is available.
   */
  promotion?: Promotion | null;
};

/**
 * Preset kitchen note (`GET /catalog/kitchen-notes/`, kitchen-notes.md § Preset model).
 * `category_ids` [] = offered on every item; else only on items in those categories.
 */
export type KitchenNote = {
  id: string;
  /** "Less spicy" — unique per shop (case-insensitive), max 30 chars. */
  text: string;
  category_ids: string[];
  sort_order: number;
  is_active: boolean;
};

/** Item adjustment kind (line-discounts.md): `nc` = complimentary (100 % off). */
export type LineDiscountType = "none" | "percent" | "fixed" | "nc";

/**
 * Item adjustment on an order line / invoice line (line-discounts.md § Fields). Every field
 * is optional: an older API (or a cached order) without them means no adjustment.
 */
export type LineDiscountFields = {
  /** Default "none". */
  discount_type?: LineDiscountType;
  /** Percent or money; "100" for nc; "0" for none. */
  discount_value?: string;
  /** Why (≥ 3 chars) — required unless none. */
  discount_reason?: string;
  /** Server-computed money off the whole line, capped at qty × unit_price. */
  discount_amount?: string;
};

export type OrderLine = LineDiscountFields & {
  id: string;
  /** Menu item id (scopes the kitchen-note presets when editing the note). */
  menu_item?: string;
  name_snapshot: string;
  quantity: string;
  /** Snapshot incl. modifier prices. */
  unit_price: string;
  /** Chosen modifiers (snapshot, link order). Missing on an older API → []. */
  modifiers?: LineModifier[];
  status: string;
  /** "Less spicy, No onion · for kid" — ≤ 80 chars (kitchen-notes.md). Missing/"" = none. */
  kitchen_note?: string;
  seat?: string;
  invoice?: string | null;
  void_reason?: string;
};

/** `merged` = lines moved into another order (table-moves.md); closed like billed/cancelled. */
export type OrderStatus =
  | "open"
  | "in_kitchen"
  | "ready"
  | "served"
  | "billed"
  | "cancelled"
  | "merged";

/** A table joined into an order by a merge (stays occupied). */
export type LinkedTable = { id: string; code: string };

export type Order = {
  id: string;
  number: string;
  /** An `OrderStatus`; typed as string so an unknown future status never breaks parsing. */
  status: string;
  table: string | null;
  /** Primary table code, then linked codes, joined with "+" ("T4+T3"). */
  table_label: string;
  /** Table seat count when dine-in; null for takeaway. */
  table_capacity?: number | null;
  invoice: string | null;
  lines: OrderLine[];
  /** Target order when `status === "merged"` (missing on an older API). */
  merged_into?: string | null;
  /** Same, if the API spells it with the model's `_id` suffix. */
  merged_into_id?: string | null;
  merged_into_number?: string | null;
  /** Tables joined into this order by a merge; [] or missing when none. */
  linked_tables?: LinkedTable[];
  /**
   * Parcel (packing-charge.md): default true for takeaway, false for dine-in; staff toggle it
   * with `POST /orders/<id>/parcel/`. Missing on an older API → use `isParcelOrder()`.
   */
  is_parcel?: boolean;
  /** Parcel contact (takeaway-tokens.md § Parcel contact): "" when none; missing on an older API. */
  parcel_name?: string;
  parcel_phone?: string;
  /**
   * Daily takeaway token (takeaway-tokens.md): set on every takeaway when the shop uses tokens.
   * Kept (history) if the order moves onto a table. Missing on an older API → null.
   */
  token_number?: number | null;
  /** Business date (YYYY-MM-DD) the number belongs to. */
  token_business_date?: string | null;
  /** "Token 23", or "" for dine-in / tokens off / moved to a table: the show-or-hide switch. */
  token_label?: string;
  /**
   * Who took the order (staff-sales.md): set on `POST /orders/`, copied on a move to an
   * empty table. null = not recorded; missing on an older API (hide the waiter bits).
   */
  taken_by?: StaffRef | null;
  /** When the order was opened (ISO). Missing on an older API. */
  created_at?: string;
};

export type InvoicePayment = {
  id: string;
  method: string;
  amount: string;
  reference: string;
  recorded_at?: string;
  /** Who recorded the payment (took the money), staff-sales.md. null = not recorded; missing on an older API. */
  received_by?: StaffRef | null;
};

export type Invoice = {
  id: string;
  number: string;
  status: string;
  total: string;
  subtotal: string;
  tax_amount: string;
  taxable_value?: string;
  gst_total?: string;
  gst_rate_percent?: string;
  tax_split_halves?: boolean;
  cgst_rate_percent?: string | null;
  sgst_rate_percent?: string | null;
  cgst_amount?: string | null;
  sgst_amount?: string | null;
  discount_type?: string;
  discount_value?: string;
  discount_amount?: string;
  discount_reason?: string;
  service_charge_type?: string;
  service_charge_value?: string;
  service_charge_amount?: string;
  amount_paid?: string;
  amount_due?: string;
  payments?: InvoicePayment[];
  /** GST bill fields (billing.md) */
  currency_code?: string;
  igst_amount?: string;
  round_off?: string;
  document_type?: "tax_invoice" | "bill_of_supply";
  service_charge_applied?: boolean;
  service_charge_label?: string;
  buyer_name?: string;
  buyer_gstin?: string;
  buyer_address?: string;
  buyer_phone?: string;
  place_of_supply_state?: string;
  /** Σ discount_amount of percent / fixed lines (line-discounts.md). Missing → 0. */
  line_discount_amount?: string;
  /** Σ discount_amount of complimentary (nc) lines. Missing → 0. */
  no_charge_amount?: string;
  /** Total 0 and every line nc (whole bill on the house). */
  is_no_charge?: boolean;
  /** order.is_parcel AND the shop charged packing when the bill was made (packing-charge.md). */
  packing_applied?: boolean;
  /** Σ line packing_amount, taxed with the food. Missing → 0. */
  packing_charge_amount?: string;
  /** Shop's "prices include GST" switch when the bill was made (tax-profile.md): GST is inside the prices. */
  prices_include_tax?: boolean;
  /** The order's `taken_by` when the bill was made (staff-sales.md). null = not recorded; missing on an older API. */
  taken_by?: StaffRef | null;
  /** Last pre-bill printed while open (quick-bill.md): the guest has it; discarding needs a manager PIN. */
  pre_bill_printed_at?: string | null;
  /** Made by the counter's Print bill · pay later: never discarded on leave, printed or not (quick-bill.md). */
  pay_later?: boolean;
};
