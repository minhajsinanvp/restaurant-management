/** After offline order.bill syncs — map provisional invoice id → server id. */
export type InvoiceResolved = {
  provisionalId: string;
  invoiceId: string;
  orderId: string | null;
};

export const INVOICE_RESOLVED_EVENT = "meelmate:invoice-resolved";

export function emitInvoiceResolved(detail: InvoiceResolved) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(INVOICE_RESOLVED_EVENT, { detail }));
}
