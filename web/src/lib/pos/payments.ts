/**
 * Payment-attempt idempotency keys + "bill is locked" errors (docs/v2/types/billing.md).
 *
 * One key per payment attempt: a retry of the *same* attempt (same bill, method, amount)
 * after a network error or lost response reuses the key, so the server returns the
 * original payment instead of recording it twice. The key is dropped once the server
 * confirmed the payment (or the outbox took it over — the outbox replays the same body).
 */
import { ApiError } from "@/lib/apiCore";

import { newClientUuid } from "./offline/outbox";

const attempts = new Map<string, string>();

function signature(invoiceId: string, method: string, amount: string): string {
  return `${invoiceId}|${method}|${amount}`;
}

/** Key for this attempt; the same attempt retried gets the same key. */
export function paymentAttemptKey(invoiceId: string, method: string, amount: string): string {
  const sig = signature(invoiceId, method, amount);
  let key = attempts.get(sig);
  if (!key) {
    key = newClientUuid();
    attempts.set(sig, key);
  }
  return key;
}

/** Forget the attempt once the payment is confirmed or queued. */
export function settlePaymentAttempt(invoiceId: string, method: string, amount: string): void {
  attempts.delete(signature(invoiceId, method, amount));
}

/** Server refused because the bill is already closed / void (HTTP 409). */
export function isInvoiceLocked(err: unknown): boolean {
  return (
    err instanceof ApiError &&
    err.status === 409 &&
    (err.code === "invoice_closed" || err.code === "invoice_void")
  );
}

export function invoiceLockedMessage(err: unknown): string {
  if (err instanceof ApiError && err.code === "invoice_void") {
    return "This bill was discarded and can't be changed. Reload the ticket.";
  }
  return "This bill is already closed and can't be changed. Use Bills → Refund for corrections.";
}
