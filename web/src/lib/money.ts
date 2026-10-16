/** Currency-aware money display — never a hardcoded symbol (CLAUDE.md "Never"). */

const moneyFormatters = new Map<string, Intl.NumberFormat>();

function formatterFor(currency: string): Intl.NumberFormat {
  const code = (currency || "INR").toUpperCase();
  let fmt = moneyFormatters.get(code);
  if (!fmt) {
    try {
      fmt = new Intl.NumberFormat("en-IN", { style: "currency", currency: code });
    } catch {
      fmt = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    moneyFormatters.set(code, fmt);
  }
  return fmt;
}

/** `Intl.NumberFormat` money with en-IN grouping, e.g. "₹1,234.50" for INR. */
export function formatCurrency(amount: string | number | null | undefined, currency: string): string {
  const n = Number(amount ?? 0);
  return formatterFor(currency).format(Number.isFinite(n) ? n : 0);
}

/** Just the symbol for a currency ("₹" for INR, "AED" for AED), e.g. for field labels. */
export function currencySymbol(currency: string): string {
  const code = (currency || "INR").toUpperCase();
  const part = formatterFor(code)
    .formatToParts(0)
    .find((p) => p.type === "currency");
  return part?.value ?? code;
}
