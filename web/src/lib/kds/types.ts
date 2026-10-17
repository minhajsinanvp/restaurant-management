import type { LineModifiersField } from "@/lib/lineModifiers";

export type OrderLine = {
  id: string;
  name_snapshot: string;
  quantity: string;
  status: string;
  kitchen_note: string;
  /**
   * Modifier names in snapshot order (kds.md / modifiers.md § Kitchen). Full `{ name, … }`
   * snapshots (the `/orders/` shape) are accepted too; missing on an older API.
   */
  modifiers?: LineModifiersField;
};

export type Order = {
  id: string;
  number: string;
  status: string;
  table_label: string;
  lines: OrderLine[];
  created_at: string;
};
