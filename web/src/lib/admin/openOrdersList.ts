/**
 * Admin → Open orders: the orders behind the dashboard's "Open orders" tile
 * (`GET /reporting/open-orders/`, docs/v2/types/reporting.md § Open orders list).
 */

export type OpenOrderRow = {
  id: string;
  number: string;
  status: "open" | "in_kitchen" | "ready" | "served";
  table_label: string;
  token_label: string;
  is_parcel: boolean;
  taken_by: { id: string; username: string; role: string } | null;
  created_at: string;
  items: { name: string; quantity: string; status: string }[];
  amount_due: string;
  bill_printed: boolean;
  currency_code: string;
};

const STATUS_LABEL: Record<OpenOrderRow["status"], string> = {
  open: "Not sent",
  in_kitchen: "In kitchen",
  ready: "Ready",
  served: "Served",
};

export function openOrderStatusLabel(status: string): string {
  return STATUS_LABEL[status as OpenOrderRow["status"]] ?? status.replace(/_/g, " ");
}

/** The POS name (lib/pos/openTickets.ts `openTicketTitle`): "Token 14 · Counter", else the
 *  label ("T4", "Takeaway"), else the order number. */
export function openOrderPlace(row: Pick<OpenOrderRow, "table_label" | "token_label" | "number">): string {
  const label = row.table_label.trim();
  if (row.token_label && label) return `${row.token_label} · ${label}`;
  return row.token_label || label || row.number;
}

/** "2× Tea, 1× Porotta" — quantities without trailing zeros ("2.000" → "2", "0.500" → "0.5"). */
export function openOrderItems(items: OpenOrderRow["items"]): string {
  return items.map((i) => `${trimQty(i.quantity)}× ${i.name}`).join(", ");
}

function trimQty(raw: string): string {
  const n = Number(raw);
  return Number.isFinite(n) ? String(n) : raw;
}

/** How long the order has been open: "4 min", "1 h 05 min", "2 d 3 h". */
export function openFor(createdAt: string, now: Date = new Date()): string {
  const mins = Math.max(0, Math.floor((now.getTime() - new Date(createdAt).getTime()) / 60000));
  if (!Number.isFinite(mins)) return "—";
  if (mins < 60) return `${mins} min`;
  const h = Math.floor(mins / 60);
  if (h < 24) return `${h} h ${String(mins % 60).padStart(2, "0")} min`;
  return `${Math.floor(h / 24)} d ${h % 24} h`;
}

/** Open longer than this looks forgotten: the row is flagged. */
export const LONG_OPEN_MINUTES = 120;

export function isLongOpen(createdAt: string, now: Date = new Date()): boolean {
  return now.getTime() - new Date(createdAt).getTime() >= LONG_OPEN_MINUTES * 60000;
}
