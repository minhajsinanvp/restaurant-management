/**
 * Remove items from a printed bill — quick-bill.md § Remove items from a printed bill.
 *
 * Pure helpers for `RemoveItemsSheet` (unit-tested) plus the API call. Quantities are kept in
 * thousandths (the API's 3 decimals) so 1.5 kg never drifts; money uses `lib/money` units.
 */
import { lineModifierNames } from "@/lib/lineModifiers";
import { moneyUnits, unitsToMoney } from "@/lib/money";
import { api } from "@/lib/pos/api";
import { IDEMPOTENCY_HEADER } from "@/lib/pos/offline/outbox";
import type { QuickCartLine, QuickDiscount } from "@/lib/pos/quickBill";
import type { Invoice, Order } from "@/lib/pos/types";

/** `GET /billing/invoices/<id>/` row fields the sheet reads. */
export type BillRow = {
  id: string;
  menu_item: string | null;
  variant: string | null;
  name_snapshot: string;
  quantity: string;
  unit_price: string;
  tax_rate?: string;
  packing_unit_charge?: string;
  modifiers?: unknown;
};

/** A bill row as a cart line (`key` = `bill:<invoice line id>`, `qty` = what is on the bill). */
export type RemovableLine = QuickCartLine & { invoiceLineId: string };

/** Invoice line id → quantity to keep. Rows not in the map keep everything. */
export type KeepMap = Record<string, number>;

export type RemoveRow = { invoice_line_id: string; quantity: string };

const MILLI = 1000;

function milli(qty: number): number {
  return Number.isFinite(qty) ? Math.round(qty * MILLI) : 0;
}

/** Thousandths back to the API's decimal string: 2000 → "2", 1500 → "1.5". */
function qtyText(m: number): string {
  const whole = Math.floor(m / MILLI);
  const frac = String(m % MILLI).padStart(3, "0").replace(/0+$/, "");
  return frac ? `${whole}.${frac}` : String(whole);
}

export function billRowToLine(row: BillRow): RemovableLine {
  return {
    key: `bill:${row.id}`,
    invoiceLineId: row.id,
    menu_item_id: row.menu_item ?? "",
    variant_id: row.variant,
    name: row.name_snapshot,
    modifier_names: lineModifierNames(row.modifiers as Parameters<typeof lineModifierNames>[0]),
    modifier_option_ids: [],
    kitchen_note: "",
    unit_price: row.unit_price,
    qty: Number(row.quantity) || 0,
    tax_rate: row.tax_rate ?? "0",
    packing_unit: row.packing_unit_charge ?? "0.00",
  };
}

/** What stays of a row (its bill quantity when untouched). */
export function keptQty(line: RemovableLine, keep: KeepMap): number {
  const k = keep[line.invoiceLineId];
  return k === undefined ? line.qty : Math.min(Math.max(k, 0), line.qty);
}

/**
 * The − / + steps of a row: whole numbers between 0 and what is on the bill, which may be a
 * fraction (1.5 → 1 → 0, then + 1 → 1.5).
 */
export function stepKeep(current: number, onBill: number, dir: -1 | 1): number {
  const cur = milli(current);
  const max = milli(onBill);
  if (dir < 0) {
    const down = cur % MILLI === 0 ? cur - MILLI : Math.floor(cur / MILLI) * MILLI;
    return Math.max(down, 0) / MILLI;
  }
  const up = (Math.floor(cur / MILLI) + 1) * MILLI;
  return Math.min(up, max) / MILLI;
}

/** The request rows: every row with something to take off, quantity = bill − kept. */
export function removeRows(lines: readonly RemovableLine[], keep: KeepMap): RemoveRow[] {
  const rows: RemoveRow[] = [];
  for (const line of lines) {
    const off = milli(line.qty) - milli(keptQty(line, keep));
    if (off > 0) rows.push({ invoice_line_id: line.invoiceLineId, quantity: qtyText(off) });
  }
  return rows;
}

/** How many items come off (Σ removed quantity), for "Remove 3 items". */
export function removedCount(lines: readonly RemovableLine[], keep: KeepMap): number {
  const m = lines.reduce((sum, line) => sum + milli(line.qty) - milli(keptQty(line, keep)), 0);
  return m / MILLI;
}

/**
 * Removed item value Σ round2(quantity × unit price), half-up — exactly the server's figure the
 * manager approval is bound to (before tax, discounts and packing).
 */
export function removedValue(lines: readonly RemovableLine[], keep: KeepMap): string {
  let cents = 0;
  for (const line of lines) {
    const off = milli(line.qty) - milli(keptQty(line, keep));
    if (off <= 0) continue;
    const priceCents = Math.round(moneyUnits(line.unit_price) / 100);
    cents += Math.floor((2 * off * priceCents + MILLI) / (2 * MILLI));
  }
  return unitsToMoney(cents * 100);
}

/** Every row taken off: the server refuses it (`bill_would_be_empty`). */
export function wouldEmptyBill(lines: readonly RemovableLine[], keep: KeepMap): boolean {
  return lines.length > 0 && lines.every((line) => milli(keptQty(line, keep)) === 0);
}

/** What stays on the bill, as cart lines for the printed-bill panel. */
export function remainingLines(lines: readonly RemovableLine[], keep: KeepMap): QuickCartLine[] {
  return lines
    .map((line) => ({ ...line, qty: keptQty(line, keep) }))
    .filter((line) => milli(line.qty) > 0)
    .map(({ invoiceLineId: _id, ...line }) => line);
}

/** The bill's own discount (percent / fixed with a value), for the estimate and the panel. */
export function billDiscount(
  invoice: Pick<Invoice, "discount_type" | "discount_value" | "discount_reason">,
): QuickDiscount | null {
  const type = invoice.discount_type;
  if ((type !== "percent" && type !== "fixed") || moneyUnits(invoice.discount_value) <= 0) return null;
  return { type, value: invoice.discount_value ?? "0", reason: invoice.discount_reason ?? "" };
}

/** Does this cashier get the PIN pad for removing items (the server decides; this is the label)? */
export function removeNeedsPin(
  isManager: boolean,
  settings: { manager_pin_required?: boolean; manager_pin_skip?: string[] } | null,
): boolean {
  if (isManager) return false;
  if (!settings) return true;
  if (settings.manager_pin_required === false) return false;
  return !(settings.manager_pin_skip ?? []).includes("remove_bill_items");
}

/**
 * `POST /orders/<order_id>/quick-remove/`: take the rows off the order's one open bill. One
 * `Idempotency-Key` per attempt; `headers` carries `X-Manager-Approval` on the PIN retry.
 */
export function postQuickRemove(opts: {
  orderId: string;
  lines: RemoveRow[];
  reason: string;
  printPreBill: boolean;
  clientUuid: string;
  headers?: Record<string, string>;
}): Promise<{ order: Order; invoice: Invoice }> {
  return api<{ order: Order; invoice: Invoice }>(`/orders/${opts.orderId}/quick-remove/`, {
    method: "POST",
    body: { lines: opts.lines, reason: opts.reason, print_pre_bill: opts.printPreBill },
    headers: { ...(opts.headers ?? {}), [IDEMPOTENCY_HEADER]: opts.clientUuid },
  });
}
