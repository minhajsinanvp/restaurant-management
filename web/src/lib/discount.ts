export type DiscountMode = "amount" | "percent";

/** Resolve cashier discount input to ₹ amount + % of subtotal. */
export function resolveDiscount(
  input: string,
  mode: DiscountMode,
  subtotal: number,
): { discount: number; discountPct: number } {
  const raw = Number(String(input).trim() || 0);
  if (!Number.isFinite(raw) || raw <= 0 || subtotal <= 0) {
    return { discount: 0, discountPct: 0 };
  }
  if (mode === "percent") {
    const discountPct = Math.min(raw, 100);
    const discount = Math.min(Math.floor((subtotal * discountPct) / 100), subtotal);
    return { discount, discountPct };
  }
  const discount = Math.min(Math.floor(raw), subtotal);
  return { discount, discountPct: (discount / subtotal) * 100 };
}
