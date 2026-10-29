/**
 * Leaving a ticket while its bill is open (quick-bill.md § Leaving an open bill): the POS never
 * asks. A bill nobody has seen, that a fresh bill would make again, is discarded on the way out —
 * its items go back to unbilled and the next Cash / UPI / Print bill gives the same total (an open
 * bill has no number yet, so there is no gap). Any other open bill simply stays open.
 */
import { isOrderClosed } from "@/lib/orderStatus";

import { orderHasItems } from "./openTickets";
import type { Invoice, Order } from "./types";

export type LeaveBill = Pick<
  Invoice,
  | "status"
  | "number"
  | "amount_paid"
  | "payments"
  | "pre_bill_printed_at"
  | "pay_later"
  | "discount_value"
  | "discount_amount"
  | "service_charge_value"
  | "service_charge_amount"
  | "buyer_name"
  | "buyer_gstin"
  | "buyer_address"
  | "buyer_phone"
  | "is_no_charge"
>;

/**
 * True when leaving may discard this bill: open and online, no payment, not printed, not a counter
 * pay-later bill (the guest walked off with it even when its slip never printed), nothing typed
 * on the bill itself (bill discount, service charge, customer details, whole-bill NC — item
 * adjustments live on the order lines and survive), and it holds every item of the ticket
 * (`otherUnbilled` = items waiting outside it; a seat or picked-items bill was split on purpose).
 */
export function discardsOnLeave(bill: LeaveBill, otherUnbilled: number): boolean {
  if (bill.status !== "open" || bill.number === "OFFLINE") return false;
  if (Number(bill.amount_paid ?? 0) > 0 || (bill.payments?.length ?? 0) > 0) return false;
  if (bill.pre_bill_printed_at || bill.pay_later) return false;
  const charges = [bill.discount_value, bill.discount_amount, bill.service_charge_value, bill.service_charge_amount];
  if (charges.some((v) => Number(v ?? 0) > 0)) return false;
  const buyer = [bill.buyer_name, bill.buyer_gstin, bill.buyer_address, bill.buyer_phone];
  if (buyer.some((v) => !!v?.trim())) return false;
  if (bill.is_no_charge) return false;
  return otherUnbilled === 0;
}

/**
 * True when leaving hands the ticket to `POST /orders/<id>/drop-empty/` (quick-bill.md § Leaving
 * an empty bill): still open, no bill on it and no item left (none added, or every one removed).
 * The server removes it when nothing was ever done with it (no KOT, print or payment; its token
 * goes back when still the newest), else cancels it ("No items left").
 */
export function dropsOnLeave(order: Pick<Order, "status" | "invoice" | "lines">): boolean {
  if (isOrderClosed(order.status) || order.invoice) return false;
  if (order.lines.some((l) => !!l.invoice)) return false;
  return !orderHasItems(order);
}
