import type { LineModifier } from "@/lib/lineModifiers";

export type FloorRow = {
  table: {
    id: string;
    code: string;
    name: string;
    display_name: string;
    capacity: number;
    status: "free" | "occupied" | "reserved" | "blocked";
  };
  current_order_id: string | null;
  current_order_number: string | null;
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
  category_name: string;
  base_price: string;
  currency_code: string;
  is_veg: boolean | null;
  image_url?: string | null;
  variants: { id: string; name: string; price: string }[];
  /** Active groups with ≥1 active option. Missing on an older API or cached menu → treat as []. */
  modifier_groups?: MenuModifierGroup[];
};

export type OrderLine = {
  id: string;
  name_snapshot: string;
  quantity: string;
  /** Snapshot incl. modifier prices. */
  unit_price: string;
  /** Chosen modifiers (snapshot, link order). Missing on an older API → []. */
  modifiers?: LineModifier[];
  status: string;
  seat?: string;
  invoice?: string | null;
  void_reason?: string;
};

export type Order = {
  id: string;
  number: string;
  status: string;
  table: string | null;
  table_label: string;
  /** Table seat count when dine-in; null for takeaway. */
  table_capacity?: number | null;
  invoice: string | null;
  lines: OrderLine[];
};

export type InvoicePayment = {
  id: string;
  method: string;
  amount: string;
  reference: string;
  recorded_at?: string;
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
};
