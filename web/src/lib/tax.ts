/** Shared bill tax math — keep in sync with backend apps.billing.tax */

export type BillTaxResult = {
  afterDiscount: number;
  tax: number;
  due: number;
  cgst: number;
  sgst: number;
  taxableValue: number;
};

export type GstSplit = {
  cgstPercent: number;
  sgstPercent: number;
  cgstLabel?: string;
  sgstLabel?: string;
};

export function computeBillTax(
  subtotal: number,
  discount: number,
  taxPercent: number,
  taxInclusive: boolean,
  split?: Partial<GstSplit> | null,
): BillTaxResult {
  const after = Math.max(0, Math.floor(subtotal) - Math.max(0, Math.floor(discount)));
  let cgstR =
    split?.cgstPercent != null ? Number(split.cgstPercent) : Number(taxPercent || 0) / 2;
  let sgstR =
    split?.sgstPercent != null ? Number(split.sgstPercent) : Number(taxPercent || 0) / 2;
  let rate = cgstR + sgstR;
  if (rate <= 0) {
    rate = Number(taxPercent) || 0;
    cgstR = rate / 2;
    sgstR = rate / 2;
  }

  if (after <= 0 || rate <= 0) {
    return { afterDiscount: after, tax: 0, due: after, cgst: 0, sgst: 0, taxableValue: after };
  }

  let taxableValue: number;
  let tax: number;
  let due: number;
  if (taxInclusive) {
    taxableValue = Math.round(after / (1 + rate / 100));
    tax = after - taxableValue;
    due = after;
  } else {
    taxableValue = after;
    tax = Math.round((after * rate) / 100);
    due = after + tax;
  }

  let cgst = 0;
  let sgst = 0;
  if (tax > 0 && rate > 0) {
    cgst = Math.round((tax * cgstR) / rate);
    sgst = tax - cgst;
  }

  return { afterDiscount: after, tax, due, cgst, sgst, taxableValue };
}
