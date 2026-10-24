/**
 * Bill history, reprint and credit notes — shared by POS (/pos/bills) and Admin
 * (/admin/bills). Contracts: docs/v2/types/billing.md, docs/v2/types/credit-notes.md.
 *
 * Each surface passes its own API client (`lib/pos/api` or `lib/admin/api`), so session,
 * tenant and branch headers stay with that surface.
 */

import type { LineModifier } from "./lineModifiers";
import { formatCurrency } from "./money";
import type { LineDiscountFields } from "./pos/types";
import { isProvisionalNumber } from "./receipt";
import type { StaffRef } from "./staffRef";

export type ApiFn = <T>(
  path: string,
  opts?: { method?: string; body?: unknown; headers?: Record<string, string> },
) => Promise<T>;

/** Like ApiFn, plus the envelope's `meta` (POS `apiWithMeta`, Admin `apiEnvelope`). */
export type ApiMetaFn = <T>(
  path: string,
  opts?: { method?: string; body?: unknown; headers?: Record<string, string> },
) => Promise<{ data: T; meta: Record<string, unknown> }>;

export type BillStatus = "open" | "closed" | "void";

/** "Paid by" filter (billing.md § Bill history `method`). */
export type BillMethod = "cash" | "upi" | "card";

/** `meta.totals` of the bill list: every bill matching the filters, not just this page. */
export type BillTotals = {
  count: number;
  total: string;
  paid: { cash: string; upi: string; card: string; other: string };
};

/** Invoice line; the item adjustment is copied from the order line (line-discounts.md). */
export type BillLine = LineDiscountFields & {
  id: string;
  name_snapshot: string;
  quantity: string;
  /** Incl. modifier prices. */
  unit_price: string;
  line_total: string;
  /** Invoice line snapshot (modifiers.md § Billing). Missing on an older API. */
  modifiers?: LineModifier[];
  /** Packing snapshot (packing-charge.md): per-unit charge and qty × unit when applied. */
  packing_unit_charge?: string;
  packing_amount?: string;
};

export type BillPayment = {
  id: string;
  method: string;
  amount: string;
  reference: string;
  /** Who recorded the payment (staff-sales.md). null = not recorded; missing on an older API. */
  received_by?: StaffRef | null;
};

export type Bill = {
  id: string;
  number: string;
  status: BillStatus;
  currency_code: string;
  subtotal: string;
  discount_amount?: string;
  discount_reason?: string;
  service_charge_amount?: string;
  service_charge_label?: string;
  tax_amount: string;
  round_off?: string;
  total: string;
  amount_paid?: string;
  amount_due?: string;
  buyer_name?: string;
  /** Item discounts / complimentary totals (line-discounts.md). Missing on an older API → 0. */
  line_discount_amount?: string;
  no_charge_amount?: string;
  is_no_charge?: boolean;
  /** Parcel bill packing (packing-charge.md). Missing on an older API → 0. */
  packing_applied?: boolean;
  packing_charge_amount?: string;
  /** Who took the order this bill came from (staff-sales.md). null = not recorded; missing on an older API. */
  taken_by?: StaffRef | null;
  closed_at: string | null;
  created_at: string;
  lines: BillLine[];
  payments: BillPayment[];
};

export type RefundReason = "returned" | "wrong_item" | "quality" | "overcharge" | "other";
export type RefundMethod = "cash" | "upi" | "card" | "none";
export type RefundMode = "full" | "lines" | "amount";

export const REFUND_REASONS: { value: RefundReason; label: string }[] = [
  { value: "returned", label: "Goods returned" },
  { value: "wrong_item", label: "Wrong item served" },
  { value: "quality", label: "Quality complaint" },
  { value: "overcharge", label: "Overcharged" },
  { value: "other", label: "Other" },
];

export const REFUND_METHODS: { value: RefundMethod; label: string }[] = [
  { value: "cash", label: "Cash" },
  { value: "upi", label: "UPI" },
  { value: "card", label: "Card" },
  { value: "none", label: "No refund (credit only)" },
];

export type CreditNoteSummary = {
  id: string;
  number: string;
  invoice: string;
  original_invoice_number: string;
  mode: RefundMode;
  reason_code: RefundReason;
  reason_note: string;
  refund_method: RefundMethod;
  total: string;
  tax_total: string;
  currency_code: string;
  issued_at: string;
  approved_by_name: string;
  created_by_name: string;
};

export type RemainingLine = {
  invoice_line_id: string;
  name: string;
  quantity: string;
  unit_price: string;
  line_total: string;
  credited_quantity: string;
  remaining_quantity: string;
  remaining_total: string;
  /** `{ name, price }` (credit-notes.md); tells same-dish lines apart. Missing on an older API. */
  modifiers?: LineModifier[];
};

export type InvoiceCredit = {
  credit_notes: CreditNoteSummary[];
  lines: RemainingLine[];
  credited_total: string;
  remaining_total: string;
};

export type CreditNoteReceipt = {
  document_title: string;
  id: string;
  credit_note_number: string;
  issued_at: string;
  is_duplicate: boolean;
  reprint_count: number;
  currency_code: string;
  original_invoice_id: string;
  original_invoice_number: string;
  original_invoice_date: string | null;
  supplier: {
    legal_name?: string;
    trade_name?: string;
    branch_name?: string;
    gstin?: string;
    fssai_license?: string;
    state_code?: string;
    state_name?: string;
    phone?: string;
    address_lines?: string[];
    address_line1?: string;
    address_line2?: string;
    city?: string;
    pincode?: string;
  };
  buyer: { name?: string; gstin?: string; phone?: string; address?: string; place_of_supply_state?: string };
  /** Original invoice's frozen place of supply (null for non-INR shops). */
  place_of_supply?: { state_code: string; state_name: string } | null;
  inter_state?: boolean;
  reason_label: string;
  reason_note: string;
  refund_method: RefundMethod;
  refund_method_label: string;
  restock: boolean;
  lines: {
    name: string;
    hsn_sac_code: string;
    quantity: string;
    unit_price: string;
    taxable_value: string;
    cgst_rate: string;
    sgst_rate: string;
    igst_rate: string;
    cgst_amount: string;
    sgst_amount: string;
    igst_amount: string;
    line_total: string;
    value_only: boolean;
    /** Copied from the invoice line for display (modifiers.md § Billing). */
    modifiers?: LineModifier[];
  }[];
  tax_summary: {
    rate_percent: string;
    taxable_value: string;
    cgst_amount: string;
    sgst_amount: string;
    igst_amount: string;
  }[];
  taxable_total: string;
  tax_total: string;
  round_off: string;
  total: string;
  created_by: string;
  approved_by: string;
};

export type CreditNoteRequest = {
  mode: RefundMode;
  lines?: { invoice_line_id: string; quantity: string }[];
  amount?: string;
  reason_code: RefundReason;
  reason_note?: string;
  refund_method: RefundMethod;
  restock?: boolean;
  idempotency_key: string;
};

export type BillFilters = {
  q?: string;
  status?: BillStatus | "";
  from?: string;
  to?: string;
  /** Waiter filter (staff-sales.md): a staff id, "me" or "none" (not recorded); "" = everyone. */
  taken_by?: string;
  method?: BillMethod | "";
  limit?: number;
  offset?: number;
};

/** Money in the bill's currency (never a hardcoded symbol). */
export function formatAmount(amount: string | number | null | undefined, currency = "INR"): string {
  return formatCurrency(amount, currency);
}

/** Open bills carry a provisional OPEN-… reference until they are closed. */
export function billLabel(bill: Pick<Bill, "number" | "status">): string {
  return isProvisionalNumber(bill.number) ? "Open bill (no number yet)" : bill.number;
}

function billQuery(f: BillFilters): URLSearchParams {
  const p = new URLSearchParams();
  if (f.q?.trim()) p.set("q", f.q.trim());
  if (f.status) p.set("status", f.status);
  if (f.from) p.set("from", f.from);
  if (f.to) p.set("to", f.to);
  if (f.taken_by?.trim()) p.set("taken_by", f.taken_by.trim());
  if (f.method) p.set("method", f.method);
  p.set("limit", String(f.limit ?? 30));
  if (f.offset) p.set("offset", String(f.offset));
  return p;
}

export function listBills(api: ApiFn, f: BillFilters): Promise<Bill[]> {
  return api<Bill[]>(`/billing/invoices/?${billQuery(f).toString()}`);
}

/** First page plus `meta.totals` (`totals=1`); totals null on an older API. */
export async function listBillsWithTotals(
  apiMeta: ApiMetaFn,
  f: BillFilters,
): Promise<{ rows: Bill[]; totals: BillTotals | null }> {
  const p = billQuery(f);
  p.set("totals", "1");
  const { data, meta } = await apiMeta<Bill[]>(`/billing/invoices/?${p.toString()}`);
  return { rows: data, totals: parseBillTotals(meta.totals) };
}

/** `meta.totals`, or null when it is missing / not the expected shape. */
export function parseBillTotals(raw: unknown): BillTotals | null {
  if (!raw || typeof raw !== "object") return null;
  const t = raw as Record<string, unknown>;
  const paid = (t.paid ?? {}) as Record<string, unknown>;
  if (typeof t.count !== "number" || t.total == null) return null;
  const str = (v: unknown) => (v == null ? "0" : String(v));
  return {
    count: t.count,
    total: str(t.total),
    paid: { cash: str(paid.cash), upi: str(paid.upi), card: str(paid.card), other: str(paid.other) },
  };
}

export function getBill(api: ApiFn, id: string): Promise<Bill> {
  return api<Bill>(`/billing/invoices/${id}/`);
}

export function getInvoiceCredit(api: ApiFn, id: string): Promise<InvoiceCredit> {
  return api<InvoiceCredit>(`/billing/invoices/${id}/credit-notes/`);
}

const JUST_REPRINTED_KEY = "meelmate.bill.just-reprinted";

/** Bills → receipt hand-off: the receipt page may print this reprint once, no 2nd PIN. */
export function markJustReprinted(id: string): void {
  try {
    window.sessionStorage.setItem(JUST_REPRINTED_KEY, id);
  } catch {
    /* convenience only: without it the receipt page asks to reprint again */
  }
}

/** True (once) when `id` was just reprinted from bill history in this tab. */
export function consumeJustReprinted(id: string): boolean {
  try {
    if (window.sessionStorage.getItem(JUST_REPRINTED_KEY) !== id) return false;
    window.sessionStorage.removeItem(JUST_REPRINTED_KEY);
    return true;
  } catch {
    return false;
  }
}

export function reprintBill(api: ApiFn, id: string, headers: Record<string, string>) {
  return api<{ invoice_number: string; is_duplicate: boolean }>(
    `/billing/invoices/${id}/reprint/`,
    { method: "POST", body: {}, headers },
  );
}

export function createCreditNote(
  api: ApiFn,
  invoiceId: string,
  body: CreditNoteRequest,
  headers: Record<string, string>,
): Promise<CreditNoteSummary> {
  return api<CreditNoteSummary>(`/billing/invoices/${invoiceId}/credit-notes/`, {
    method: "POST",
    body,
    headers,
  });
}

export function getCreditNoteReceipt(api: ApiFn, id: string): Promise<CreditNoteReceipt> {
  return api<CreditNoteReceipt>(`/billing/credit-notes/${id}/receipt/`);
}
