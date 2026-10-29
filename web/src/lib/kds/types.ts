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
  /** When the line went to the kitchen (one send = one timestamp); null / missing before
   * service-speed.md or on an older API. */
  sent_at?: string | null;
  /** The dish's normal minutes (learned or set); null when cooking time is off or unknown. */
  normal_minutes?: number | null;
};

export type Order = {
  id: string;
  number: string;
  status: string;
  table_label: string;
  lines: OrderLine[];
  created_at: string;
  /** Daily takeaway token (takeaway-tokens.md); null / missing on dine-in or an older API. */
  token_number?: number | null;
  /** "Token 23", or "" when the card shows no token (dine-in, tokens off, moved to a table). */
  token_label?: string;
};
