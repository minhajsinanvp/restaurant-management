/**
 * Packing charge on parcel orders — pure helpers (contract: docs/v2/types/packing-charge.md).
 * No React, no network: the Parcel chip, ticket totals, offline bill estimate and the admin
 * menu drawer build on these; tests/unit/packing.test.ts covers them.
 *
 * Money stays in decimal strings through `lib/money.ts` (exact units). The ticket preview
 * mirrors the server rule (Σ qty × item packing_charge on non-void, non-complimentary lines
 * of a parcel order in a shop that charges packing); once a bill exists the UI shows the
 * bill's own `packing_charge_amount` instead.
 */

import { moneyUnits, unitsToMoney } from "@/lib/money";

import { lineGross } from "./lineDiscounts";
import type { LineDiscountType } from "./types";

/** Outbox kind for `POST /orders/<id>/parcel/` (scope = the order id). */
export const PARCEL_JOB_KIND = "order.parcel";

/** Shown under the Parcel chip while offline with an open bill (it changes the amount due). */
export const PARCEL_OPEN_BILL_OFFLINE_MESSAGE = "Needs a connection while a bill is open.";

/** The open bill is an offline estimate still waiting to sync; the server has no bill yet. */
export const PARCEL_BILL_SYNC_MESSAGE = "Wait for the bill to sync, then change Parcel.";

/** Open bill + a role that may not bill (waiter with `waiters_can_bill` off): the server refuses too. */
export const PARCEL_NO_BILLING_MESSAGE = "A bill is open: only staff who can bill can change Parcel.";

/** `packing_charge_enabled` from `GET /tenant/settings/`; missing (older API) → off. */
export function shopChargesPacking(settings: { packing_charge_enabled?: unknown } | null | undefined): boolean {
  return settings?.packing_charge_enabled === true;
}

/** `Order.is_parcel`, or the server default when an older API omits it: takeaway = parcel. */
export function isParcelOrder(order: { table: string | null; is_parcel?: boolean | null }): boolean {
  return typeof order.is_parcel === "boolean" ? order.is_parcel : !order.table;
}

/** An item's per-unit packing charge as "0.00"-style money; missing / blank / negative → "0.00". */
export function itemPackingCharge(item: { packing_charge?: string | number | null } | null | undefined): string {
  return unitsToMoney(Math.max(0, moneyUnits(item?.packing_charge ?? "0")));
}

type PackingLine = {
  quantity: string;
  status?: string;
  discount_type?: LineDiscountType;
  /** Menu item id; missing on an older API → no packing preview for the line. */
  menu_item?: string;
};

/** Void lines and complimentary (nc) lines never carry packing. */
export function lineCarriesPacking(line: Pick<PackingLine, "status" | "discount_type">): boolean {
  return line.status !== "void" && line.discount_type !== "nc";
}

/**
 * Ticket preview before a bill exists: Σ qty × item `packing_charge` over lines that carry
 * packing, only when the order is a parcel and the shop charges packing. Items not on the
 * (cached) menu any more count 0 — the bill is the source of truth.
 */
export function previewTicketPacking(
  lines: ReadonlyArray<PackingLine>,
  menu: ReadonlyArray<{ id: string; packing_charge?: string | number | null }>,
  opts: { parcel: boolean; enabled: boolean },
): string {
  if (!opts.parcel || !opts.enabled) return "0.00";
  const unitById = new Map(menu.map((m) => [m.id, itemPackingCharge(m)]));
  let total = 0;
  for (const line of lines) {
    if (!lineCarriesPacking(line) || !line.menu_item) continue;
    const unit = unitById.get(line.menu_item);
    if (!unit || moneyUnits(unit) === 0) continue;
    total += moneyUnits(lineGross({ quantity: line.quantity, unit_price: unit }));
  }
  return unitsToMoney(total);
}

/** The bill's own packing (`packing_charge_amount`); missing, not applied or negative → "0.00". */
export function invoicePacking(invoice: {
  packing_applied?: boolean | null;
  packing_charge_amount?: string | null;
}): string {
  if (invoice.packing_applied === false) return "0.00";
  return unitsToMoney(Math.max(0, moneyUnits(invoice.packing_charge_amount ?? "0")));
}

/** Is there a packing amount worth a totals row? */
export function hasPacking(amount: string | null | undefined): boolean {
  return moneyUnits(amount ?? "0") > 0;
}

/**
 * How a Parcel tap is sent (packing-charge.md § POS UI):
 * - `queue`: no open bill → `mutateOrQueue` (kind `order.parcel`, queued while offline);
 * - `online`: open bill → straight to the API (it changes the amount due), then refetch the bill;
 * - `offline_blocked`: open bill while offline → refuse with {@link PARCEL_OPEN_BILL_OFFLINE_MESSAGE};
 * - `sync_blocked`: the open bill is an offline estimate the server hasn't created yet.
 */
export type ParcelRoute = "queue" | "online" | "offline_blocked" | "sync_blocked";

export function parcelRoute(ctx: { openBill: boolean; provisionalBill: boolean; online: boolean }): ParcelRoute {
  if (!ctx.openBill) return "queue";
  if (!ctx.online) return "offline_blocked";
  if (ctx.provisionalBill) return "sync_blocked";
  return "online";
}

/** The request for `POST /orders/<id>/parcel/` (outbox-ready). */
export function parcelRequest(orderId: string, isParcel: boolean) {
  return {
    path: `/orders/${orderId}/parcel/`,
    method: "POST" as const,
    body: { is_parcel: isParcel },
    kind: PARCEL_JOB_KIND,
    scope: orderId,
  };
}

/** Staff note after a change. */
export function parcelMessage(isParcel: boolean, packingOn: boolean, queued = false): string {
  if (queued) return `Offline — parcel ${isParcel ? "on" : "off"} queued. Syncs when online.`;
  if (!packingOn) return isParcel ? "Marked as parcel" : "Not a parcel";
  return isParcel ? "Parcel — packing charge added" : "Not a parcel — no packing charge";
}

/* ---- Admin: menu item "Packing charge (per unit, parcel orders)" field ---- */

const PACKING_RE = /^\d+(\.\d{1,2})?$/;

/** Problem with the typed packing charge, or null (blank = 0 = none). Must be ≥ 0, ≤ 2 decimals. */
export function packingChargeError(raw: string): string | null {
  const value = raw.trim();
  if (!value) return null;
  if (value.startsWith("-")) return "Packing charge can't be negative.";
  if (!PACKING_RE.test(value)) return "Enter an amount like 5 or 2.50 (0 for none).";
  return null;
}

/** API value for the field: blank → "0.00", "5" → "5.00". Call after {@link packingChargeError}. */
export function packingChargeValue(raw: string): string {
  return unitsToMoney(Math.max(0, moneyUnits(raw.trim() || "0")));
}

/** Form value for an existing item: "" when 0 (the placeholder says 0), else "5" / "2.5". */
export function packingChargeInput(item: { packing_charge?: string | number | null } | null | undefined): string {
  const units = moneyUnits(itemPackingCharge(item));
  return units > 0 ? unitsToMoney(units, 0) : "";
}
