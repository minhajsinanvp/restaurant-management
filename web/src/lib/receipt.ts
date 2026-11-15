/** Receipt payload — contract: docs/v2/types/receipt.md. All money values are strings. */

/** receipt.md § Bill looks: how a shop's bills are laid out (superadmin picks it per shop). */
export type BillLook = "classic" | "khamang";

export type ReceiptLine = {
  name: string;
  hsn_sac_code: string;
  quantity: string;
  unit_price: string;
  amount: string;
  taxable_value: string;
  /** Combined GST % ("5"); null on a Bill of Supply. */
  tax_rate: string | null;
  line_total: string;
  /** Per-unit add-ons, already inside `unit_price` (modifiers.md). Missing on an older API. */
  modifiers?: ReceiptLineModifier[];
  /** Item adjustment (line-discounts.md); null / missing = none. `amount` is money off the line. */
  discount?: ReceiptLineDiscount | null;
  /** qty × packing unit charge, inside `taxable_value` (packing-charge.md). Missing → 0. */
  packing_amount?: string;
};

export type ReceiptLineModifier = { name: string; price: string };

export type ReceiptLineDiscount = {
  type: "percent" | "fixed" | "nc";
  value: string;
  reason: string;
  amount: string;
};

export type ReceiptTaxRow = {
  rate: string;
  taxable_value: string;
  cgst_rate: string;
  cgst_amount: string;
  sgst_rate: string;
  sgst_amount: string;
  igst_rate: string;
  igst_amount: string;
  tax_amount: string;
};

export type Receipt = {
  shop_name: string;
  shop_code: string;
  currency_code: string;
  document_type: "tax_invoice" | "bill_of_supply";
  /** receipt.md § Compact bill: "compact" on every bill. Missing on an older API → full. */
  layout?: "full" | "compact";
  /** "BILL" on every bill since 2026-10-29 (receipt.md § Bill looks). */
  document_title: string;
  /** receipt.md § Bill looks. Missing (older API) or unknown → classic; see {@link billLook}. */
  bill_look?: BillLook;
  /** "Billing software: MeelMate" or "": the bill's last line when not empty. Missing → none. */
  brand_line?: string;
  /** Open bill: provisional number, prints as a pre-bill (not a tax invoice). */
  is_provisional: boolean;
  invoice_number: string;
  status: string;
  is_duplicate: boolean;
  reprint_count: number;
  closed_at: string | null;
  issued_at: string | null;
  issued_at_local: string;
  timezone: string;
  /**
   * Paper for browser printing: the branch Bills printer's paper, set by superadmin
   * (print-jobs.md § Paper width). Missing on an older API → 80.
   */
  paper_mm?: 58 | 80;
  table_label: string;
  /** The order sits at a table: compact bills print its table (receipt.md § Compact bill). */
  at_table?: boolean;
  order_number: string | null;
  /** Takeaway token (takeaway-tokens.md) → large "TOKEN 23" block. Missing on an older API. */
  token_number?: number | null;
  /** "Token 23", or "" when the bill shows no token. */
  token_label?: string;
  /** Parcel contact (takeaway-tokens.md § Parcel contact): under the token; "" / missing when none. */
  parcel_name?: string;
  parcel_phone?: string;
  /**
   * The waiter who took the order, when the shop's `bill_waiter_name` switch is on and that staff
   * member has the Waiter role (receipt.md § Bill looks); "" or missing = no waiter line.
   */
  waiter_name?: string;
  supplier: {
    legal_name: string;
    trade_name: string;
    branch_name: string;
    gstin: string;
    fssai_license: string;
    address_lines: string[];
    state_code: string;
    state_name: string;
    phone: string;
    tax_regime: string;
  };
  buyer: { name: string; gstin: string; address: string; phone: string } | null;
  place_of_supply: { state_code: string; state_name: string } | null;
  inter_state: boolean;
  reverse_charge: boolean;
  lines: ReceiptLine[];
  subtotal: string;
  /** Σ percent / fixed item discounts; shown before the bill discount. Missing → 0. */
  line_discount_amount?: string;
  /** Σ complimentary (nc) lines. Missing → 0. */
  no_charge_amount?: string;
  /** Whole bill on the house → "COMPLIMENTARY — NO CHARGE" banner. */
  is_no_charge?: boolean;
  discount_amount: string;
  discount_reason: string;
  service_charge: {
    applied: boolean;
    label: string;
    type: string;
    value: string;
    amount: string;
  };
  /** Σ line packing on a parcel bill; "Packing charge" row after service charge. Missing → 0. */
  packing_charge_amount?: string;
  /** Prices already include GST (tax-profile.md): the GST rows are "included", not added. */
  prices_include_tax?: boolean;
  taxable_value: string;
  tax_summary: ReceiptTaxRow[];
  cgst_total: string;
  sgst_total: string;
  igst_total: string;
  tax_amount: string;
  round_off: string;
  total: string;
  grand_total: string;
  amount_in_words: string;
  amount_paid: string;
  amount_due: string;
  payments: { method: string; amount: string; reference: string }[];
  fssai_line: string;
  legend: string;
  footer: string;
  upi_qr: { uri: string; vpa: string; payee_name: string; amount: string } | null;
};

/** `@page` / layout width for a receipt: its `paper_mm` (58 | 80), else 80. */
export function receiptPaper(receipt: Pick<Receipt, "paper_mm"> | null | undefined): "58" | "80" {
  return receipt?.paper_mm === 58 ? "58" : "80";
}

/** The look to print: "khamang" only when the server says so; missing / unknown → "classic". */
export function billLook(receipt: { bill_look?: unknown } | null | undefined): BillLook {
  return receipt?.bill_look === "khamang" ? "khamang" : "classic";
}

/** Khamang style footer when the shop has no message of its own (receipt.md § Bill looks). */
export const KHAMANG_THANKS = "Thank You, Visit Again!";

/** The big total's label on both looks (receipt.md § Bill looks; Classic said GRAND TOTAL until 2026-10-30). */
export const BILL_AMOUNT_LABEL = "BILL AMOUNT";

/** The waiter's name to print, trimmed; "" when the bill shows none (also on an older API). */
export function receiptWaiter(receipt: { waiter_name?: unknown } | null | undefined): string {
  return typeof receipt?.waiter_name === "string" ? receipt.waiter_name.trim() : "";
}

const amountFormatters = {
  0: new Intl.NumberFormat("en-IN", { minimumFractionDigits: 0, maximumFractionDigits: 0 }),
  2: new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
} as const;

/**
 * Plain number with Indian grouping (for dense receipt columns), no currency sign: 2 dp, or
 * `fractionDigits` 0 for a whole amount ("180"; Khamang item rows, receipt.md § Bill looks).
 */
export function formatAmount(amount: string | number | null | undefined, fractionDigits: 0 | 2 = 2): string {
  const n = Number(amount ?? 0);
  return amountFormatters[fractionDigits].format(Number.isFinite(n) ? n : 0);
}

/** A money value with no paise: "180.00" → true, "179.50" → false. */
export function isWholeAmount(amount: string | number | null | undefined): boolean {
  const n = Number(amount ?? 0);
  return Number.isFinite(n) && Math.round(n * 100) % 100 === 0;
}

/**
 * Khamang style (receipt.md § Bill looks): rates and amounts drop ".00" only when every item
 * row (rate and amount) is whole; one row with paise keeps paise on every row.
 */
export function itemRowsWhole(lines: ReadonlyArray<Pick<ReceiptLine, "unit_price" | "amount">>): boolean {
  return lines.length > 0 && lines.every((ln) => isWholeAmount(ln.unit_price) && isWholeAmount(ln.amount));
}

/** Open bills carry a provisional `OPEN-…` reference until close (invoice-numbering.md). */
export function isProvisionalNumber(number: string | null | undefined): boolean {
  return !number || number.startsWith("OPEN-") || number === "OFFLINE";
}

/** Staff-facing bill reference: never shows a provisional OPEN-… string as a number. */
export function displayBillNumber(number: string | null | undefined): string {
  return isProvisionalNumber(number) ? "Open bill (draft — not a tax invoice)" : (number as string);
}
