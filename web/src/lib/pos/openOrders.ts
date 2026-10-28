/**
 * Open orders screen (`/pos/open`, quick-bill.md § Open orders screen): every open order
 * without a bill, its items and its total, with Cash / UPI / Card and Print bill (pay later)
 * on each card. Pure helpers (item lines, card states, notes) plus the two calls.
 *
 * Billing here is online only: the total on the card has to be the server's (`bill_preview`),
 * so a tap is never queued in the outbox.
 */
import { lineModifierNames } from "@/lib/lineModifiers";
import { ApiError, api, apiWithMeta } from "@/lib/pos/api";
import { IDEMPOTENCY_HEADER } from "@/lib/pos/offline/outbox";
import { changedTotal, type QuickPayMethod } from "@/lib/pos/quickBill";
import type { Invoice, Order } from "@/lib/pos/types";

/** The bill `POST /orders/<id>/bill/` would make right now (no invoice row written). */
export type BillPreview = {
  subtotal: string;
  /** Item discounts and complimentary lines (missing on an older API = 0). */
  line_discount_amount?: string;
  no_charge_amount?: string;
  packing_charge_amount: string;
  service_charge_amount: string;
  tax_amount: string;
  round_off: string;
  total: string;
  currency_code: string;
};

/** `GET /orders/open/` row: the order plus its bill preview (null = nothing to bill). */
export type OpenOrder = Order & { bill_preview: BillPreview | null };

/** One tap on a card: Cash / UPI / Card (paid and closed) or Print bill (pay later). */
export type CheckoutTap = { action: "pay"; method: QuickPayMethod } | { action: "bill" };

export type CheckoutBody = {
  action: "pay" | "bill";
  payment?: { method: QuickPayMethod };
  /** The total the card showed. */
  expected_total: string;
};

export type CheckoutResult = { order: Order; invoice: Invoice };

/** Newest first, at most 100 (the server's order). */
export function fetchOpenOrders(): Promise<OpenOrder[]> {
  return api<OpenOrder[]>("/orders/open/");
}

/** Card's Card button sends no reference, like Quick bill's Card. */
export function checkoutBody(tap: CheckoutTap, expectedTotal: string): CheckoutBody {
  return tap.action === "pay"
    ? { action: "pay", payment: { method: tap.method }, expected_total: expectedTotal }
    : { action: "bill", expected_total: expectedTotal };
}

/**
 * `POST /orders/<id>/checkout/` with a fresh `Idempotency-Key` per tap. Never queued: offline
 * (or a network failure) throws `network_error`, and the card says to reconnect.
 */
export async function postCheckout(
  orderId: string,
  tap: CheckoutTap,
  expectedTotal: string,
  idempotencyKey: string,
): Promise<{ data: CheckoutResult; printSkipped: boolean }> {
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    throw new ApiError(0, "network_error", "Offline");
  }
  const { data, meta } = await apiWithMeta<CheckoutResult>(`/orders/${orderId}/checkout/`, {
    method: "POST",
    body: checkoutBody(tap, expectedTotal),
    headers: { [IDEMPOTENCY_HEADER]: idempotencyKey },
  });
  return { data, printSkipped: meta.bill_print_skipped === true };
}

// ---- Items on a card ------------------------------------------------------------------

export type OpenOrderItem = {
  key: string;
  /** "2", "1.5". */
  qty: string;
  name: string;
  /** Option names, shown small under the item. */
  modifiers: string[];
  /** "2 × Chicken biryani". */
  text: string;
};

/** Cards stay short: more rows than this collapse into "+ N more". */
export const CARD_ITEM_ROWS = 8;

/** "2", "0.5", "1.25" — three decimals at most, no trailing zeros. */
export function qtyText(qty: number): string {
  return Number.isInteger(qty) ? String(qty) : String(Math.round(qty * 1000) / 1000);
}

/**
 * The card's item rows, in ticket order: void lines left out, the same dish with the same
 * options on two lines shown once ("1 × Tea" + "2 × Tea" → "3 × Tea").
 */
export function openOrderItems(
  order: Pick<Order, "lines">,
  maxRows: number = CARD_ITEM_ROWS,
): { items: OpenOrderItem[]; more: number } {
  const rows = new Map<string, { qty: number; name: string; modifiers: string[] }>();
  for (const line of order.lines) {
    if (line.status === "void") continue;
    const qty = Number(line.quantity) || 0;
    if (qty <= 0) continue;
    const modifiers = lineModifierNames(line.modifiers);
    const key = `${line.name_snapshot}\u0000${modifiers.join("\u0000")}`;
    const row = rows.get(key);
    if (row) row.qty += qty;
    else rows.set(key, { qty, name: line.name_snapshot, modifiers });
  }
  const all = Array.from(rows, ([key, r]) => {
    const qty = qtyText(r.qty);
    return { key, qty, name: r.name, modifiers: r.modifiers, text: `${qty} × ${r.name}` };
  });
  const shown = all.length > maxRows ? all.slice(0, maxRows - 1) : all;
  return { items: shown, more: all.length - shown.length };
}

// ---- What a card offers ---------------------------------------------------------------

/**
 * - `bill`: Cash · UPI · Card · Print bill.
 * - `offline`: the same buttons, switched off, "Reconnect to bill".
 * - `no_items`: nothing to bill ("No items"), no buttons.
 * - `no_rights`: this role can't bill (`roleCanBill` false), no buttons.
 */
export type CardBilling = "bill" | "offline" | "no_items" | "no_rights";

export function cardBilling(
  order: Pick<OpenOrder, "bill_preview">,
  opts: { canBill: boolean; online: boolean },
): CardBilling {
  if (!order.bill_preview) return "no_items";
  if (!opts.canBill) return "no_rights";
  return opts.online ? "bill" : "offline";
}

// ---- Card state -----------------------------------------------------------------------

export type CardNotice = { tone: "changed" | "error"; text: string };

/** One card: the tap waiting for an answer (busy), and what the last tap left on it. */
export type CardState = { busy: CheckoutTap | null; notice: CardNotice | null };

export const IDLE_CARD: CardState = { busy: null, notice: null };

export const TOTAL_CHANGED_TEXT = "Total changed — tap again";
export const RECONNECT_TEXT = "Reconnect to bill";

/** Why a checkout failed, as far as the screen cares. */
export type CheckoutFailure =
  | { kind: "total_changed"; total: string | null }
  | { kind: "already_billed" }
  | { kind: "not_found" }
  | { kind: "offline" }
  | { kind: "error"; message: string };

export function checkoutFailure(err: unknown): CheckoutFailure {
  if (!(err instanceof ApiError)) return { kind: "error", message: "Billing failed — try again" };
  if (err.status === 0 || err.code === "network_error") return { kind: "offline" };
  if (err.code === "total_changed") return { kind: "total_changed", total: changedTotal(err.details) };
  if (err.code === "already_billed") return { kind: "already_billed" };
  if (err.status === 404) return { kind: "not_found" };
  // The message carries "(Ref: <request_id>)" for support.
  return { kind: "error", message: err.message };
}

export type CardEvent = { type: "tap"; tap: CheckoutTap } | { type: "failed"; failure: CheckoutFailure };

/**
 * Card transitions. A tap while busy changes nothing (one request per card at a time). A
 * failure ends busy: a changed total asks for another tap, an error stays on the card until
 * the next tap; `already_billed` / `not_found` clear it (the list refreshes, the page says why).
 * Success has no state: the card leaves the list.
 */
export function nextCardState(state: CardState, event: CardEvent): CardState {
  if (event.type === "tap") return state.busy ? state : { busy: event.tap, notice: null };
  const f = event.failure;
  switch (f.kind) {
    case "total_changed":
      return { busy: null, notice: { tone: "changed", text: TOTAL_CHANGED_TEXT } };
    case "offline":
      return { busy: null, notice: { tone: "error", text: `You're offline — ${RECONNECT_TEXT.toLowerCase()}.` } };
    case "error":
      return { busy: null, notice: { tone: "error", text: f.message } };
    default:
      return IDLE_CARD;
  }
}

/** 409 `total_changed`: the card shows the server's new total, so the next tap sends it. */
export function withPreviewTotal(orders: readonly OpenOrder[], orderId: string, total: string): OpenOrder[] {
  return orders.map((o) =>
    o.id === orderId && o.bill_preview ? { ...o, bill_preview: { ...o.bill_preview, total } } : o,
  );
}

/** Drop states of cards no longer listed, except one still waiting for its answer. */
export function pruneCards(
  cards: Readonly<Record<string, CardState>>,
  orders: readonly Pick<OpenOrder, "id">[],
): Record<string, CardState> {
  const listed = new Set(orders.map((o) => o.id));
  const out: Record<string, CardState> = {};
  for (const [id, state] of Object.entries(cards)) {
    if (listed.has(id) || state.busy) out[id] = state;
  }
  return out;
}

// ---- Notes ----------------------------------------------------------------------------

/** "Token 14", else the label ("T4", "Takeaway"), else the order number. */
export function openOrderName(order: Pick<Order, "token_label" | "token_number" | "table_label" | "number">): string {
  const token = order.token_label || (order.token_number ? `Token ${order.token_number}` : "");
  return token || order.table_label || order.number;
}

const METHOD_WORD: Record<QuickPayMethod, string> = { cash: "cash", upi: "UPI", card: "card" };

/** "Token 14 paid · ₹410.00 cash", or "Token 14: bill printed — it's in Unpaid bills". */
export function checkoutDoneText(
  order: Pick<Order, "token_label" | "token_number" | "table_label" | "number">,
  tap: CheckoutTap,
  amountText: string,
): string {
  const name = openOrderName(order);
  return tap.action === "pay"
    ? `${name} paid · ${amountText} ${METHOD_WORD[tap.method]}`
    : `${name}: bill printed — it's in Unpaid bills`;
}

/** The page note for a failure that refreshes the list; null when the card shows it. */
export function checkoutFailureNote(
  order: Pick<Order, "token_label" | "token_number" | "table_label" | "number">,
  failure: CheckoutFailure,
): string | null {
  const name = openOrderName(order);
  if (failure.kind === "already_billed") return `${name} was already billed — list updated. Check Unpaid bills.`;
  if (failure.kind === "not_found") return `${name} is no longer open in this shop — list updated.`;
  return null;
}
