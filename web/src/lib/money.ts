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

const wholeFormatters = new Map<string, Intl.NumberFormat>();

/**
 * Menu-style money: whole amounts drop the decimals ("₹140"), others keep them ("₹140.50").
 * Same currency handling as `formatCurrency` (falls back to a plain number on a bad code).
 */
export function formatMenuMoney(amount: string | number | null | undefined, currency: string): string {
  const n = Number(amount ?? 0);
  const value = Number.isFinite(n) ? n : 0;
  if (!Number.isInteger(value)) return formatCurrency(value, currency);
  const code = (currency || "INR").toUpperCase();
  let fmt = wholeFormatters.get(code);
  if (!fmt) {
    const whole = { minimumFractionDigits: 0, maximumFractionDigits: 0 };
    try {
      fmt = new Intl.NumberFormat("en-IN", { style: "currency", currency: code, ...whole });
    } catch {
      fmt = new Intl.NumberFormat("en-IN", whole);
    }
    wholeFormatters.set(code, fmt);
  }
  return fmt.format(value);
}

/** Just the symbol for a currency ("₹" for INR, "AED" for AED), e.g. for field labels. */
export function currencySymbol(currency: string): string {
  const code = (currency || "INR").toUpperCase();
  const part = formatterFor(code)
    .formatToParts(0)
    .find((p) => p.type === "currency");
  return part?.value ?? code;
}

/*
 * Decimal-safe money arithmetic. API amounts are decimal strings ("140.50"); adding them as
 * floats drifts (0.1 + 0.2). These helpers work in integer units of 1/10 000, which is exact
 * for every ISO currency (at most 3 decimals) and safe up to ~900 billion.
 */
const MONEY_SCALE = 4;
const MONEY_FACTOR = 10 ** MONEY_SCALE;

/** "140.5" → 1405000 (units of 1/10 000). Blank or garbage → 0; beyond 4 dp rounds half-up. */
export function moneyUnits(amount: string | number | null | undefined): number {
  if (typeof amount === "number") return Number.isFinite(amount) ? Math.round(amount * MONEY_FACTOR) : 0;
  const m = /^([+-])?(\d*)(?:\.(\d*))?$/.exec(String(amount ?? "").trim());
  if (!m || (!m[2] && !m[3])) return 0;
  const digits = (m[3] || "").padEnd(MONEY_SCALE + 1, "0");
  let frac = Number(digits.slice(0, MONEY_SCALE));
  if (Number(digits[MONEY_SCALE]) >= 5) frac += 1;
  const units = Number(m[2] || "0") * MONEY_FACTOR + frac;
  return m[1] === "-" ? -units : units;
}

/** Units back to a plain decimal string with at least `minDecimals` places ("160.00", "1.125"). */
export function unitsToMoney(units: number, minDecimals = 2): string {
  const abs = Math.abs(Math.round(units));
  let frac = String(abs % MONEY_FACTOR).padStart(MONEY_SCALE, "0");
  while (frac.length > minDecimals && frac.endsWith("0")) frac = frac.slice(0, -1);
  const sign = units < 0 && abs > 0 ? "-" : "";
  return `${sign}${Math.floor(abs / MONEY_FACTOR)}${frac ? `.${frac}` : ""}`;
}

/** Exact sum of decimal money strings: addMoney("0.10", "0.20") === "0.30". */
export function addMoney(...amounts: (string | number | null | undefined)[]): string {
  return unitsToMoney(amounts.reduce<number>((sum, a) => sum + moneyUnits(a), 0));
}

/** Exact amount × whole quantity: multiplyMoney("19.99", 3) === "59.97". */
export function multiplyMoney(amount: string | number | null | undefined, quantity: number): string {
  const q = Number.isFinite(quantity) ? Math.round(quantity) : 0;
  return unitsToMoney(moneyUnits(amount) * q);
}
