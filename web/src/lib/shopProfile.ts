/**
 * Shop legal profile (bill header) — contract: docs/v2/types/shop-profile.md.
 * Client-side checks mirror backend/apps/core/gst.py so staff see errors inline;
 * the server stays the source of truth.
 */

import { formatCurrency, formatMenuMoney } from "@/lib/money";

export type TaxRegime = "regular" | "specified_premises" | "composition" | "unregistered";

/** Not GST registered means no GSTIN (the server refuses one with the same rule). */
export function unregisteredGstinError(regime: TaxRegime | string | undefined, gstin: string): string | null {
  if (regime !== "unregistered" || !normalizeGstin(gstin)) return null;
  return "A shop that is not GST registered has no GSTIN. Clear it, or choose Regular or Composition.";
}

export type ShopProfile = {
  name: string;
  legal_name: string;
  gstin: string;
  fssai_license: string;
  tax_regime: TaxRegime;
  state_code: string;
  state_name: string;
  address_line1: string;
  address_line2: string;
  city: string;
  pincode: string;
  phone: string;
  bill_footer: string;
  upi_vpa: string;
  upi_payee_name: string;
  currency_code: string;
  timezone: string;
  /** Fields a legal Indian bill still needs (empty when complete). */
  missing: string[];
};

/** `Tenant.public_page` (shop-page.md § Tenant field); PATCH any subset as `{ public_page }`. */
export type PublicPageSettings = {
  enabled: boolean;
  tagline: string;
  about: string;
  hours: string;
  /** Instagram handle without "@" (the API also accepts "@handle" or a profile URL). */
  instagram: string;
  maps_url: string;
  show_prices: boolean;
  /** "#RRGGBB", or "" for the default theme. */
  accent: string;
};

/** quick-bill.md § Printing when a bill is paid. */
export type PaidBillPrint = "always" | "skip_after_pre_bill" | "on_request";

export const PAID_BILL_PRINT_CHOICES: { value: PaidBillPrint; label: string; help: string }[] = [
  {
    value: "always",
    label: "Print every time a bill is paid",
    help: "Cash, UPI or Card prints the bill. A bill printed before payment prints again as the tax invoice.",
  },
  {
    value: "skip_after_pre_bill",
    label: "Don't print again if the guest has the pre-bill",
    help: "Print bill · pay later, then Cash: one slip. Paying without a printed bill still prints it once.",
  },
  {
    value: "on_request",
    label: "Print only when asked",
    help: "Paying never prints. Tap Print when the guest wants the bill. Print bill · pay later still prints.",
  },
];

export type ShopSettings = ShopProfile & {
  waiters_can_bill: boolean;
  /**
   * Charge each item's packing charge on parcel orders (packing-charge.md). Default false;
   * missing on an older API (the admin toggle stays hidden then).
   */
  packing_charge_enabled?: boolean;
  /**
   * Menu prices already include GST (tax-profile.md § Tax-inclusive prices). Default false;
   * missing on an older API (the admin toggle stays hidden then).
   */
  prices_include_tax?: boolean;
  /**
   * Daily token numbers on takeaway orders (takeaway-tokens.md). Default true; missing on an
   * older API (the admin "Counter tokens" panel stays hidden then).
   */
  tokens_enabled?: boolean;
  /** Restart the token count at 1 after this number (default 999; 0 = never; else 9..9999). */
  token_max?: number;
  /**
   * What prints when a bill is paid (quick-bill.md § Printing when a bill is paid). Default
   * "always"; missing on an older API (the choice stays hidden then).
   */
  paid_bill_print?: PaidBillPrint;
  /**
   * Manager PIN (manager-approval.md § Shop setting): off = no action asks; `manager_pin_skip`
   * = the actions that don't ask. Missing on an older API (the panel stays hidden then).
   */
  manager_pin_required?: boolean;
  manager_pin_skip?: string[];
  /**
   * Public landing page at `{slug}.meelmate.in/` (shop-page.md), defaults filled. Missing on
   * an older API (the admin "Public page" panel stays hidden then).
   */
  public_page?: PublicPageSettings;
  options: {
    tax_regimes: { value: TaxRegime; label: string; help: string }[];
    states: { code: string; name: string }[];
    /** Actions a shop can stop asking the PIN for, in display order (manager-approval.md). */
    manager_pin_actions?: { value: string; label: string; help: string }[];
  };
};

export type ShopProfileField = Exclude<
  keyof ShopProfile,
  "name" | "state_name" | "currency_code" | "timezone" | "missing"
>;

export const MISSING_LABELS: Record<string, string> = {
  legal_name: "Legal name",
  gstin: "GSTIN",
  fssai_license: "FSSAI licence number",
  state_code: "State",
  address_line1: "Address",
};

const GSTIN_RE = /^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
const CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ";

export function gstinCheckChar(first14: string): string {
  let total = 0;
  for (let i = 0; i < first14.length; i += 1) {
    const value = CHARSET.indexOf(first14[i]);
    const product = value * (i % 2 ? 2 : 1);
    total += Math.floor(product / 36) + (product % 36);
  }
  return CHARSET[(36 - (total % 36)) % 36];
}

export function normalizeGstin(value: string): string {
  return value.replace(/\s+/g, "").toUpperCase();
}

/** Returns an error message, or null when blank/valid. */
export function gstinError(value: string, stateCode?: string): string | null {
  const g = normalizeGstin(value);
  if (!g) return null;
  if (g.length !== 15) return "GSTIN must be 15 characters";
  if (!GSTIN_RE.test(g)) return "GSTIN format is invalid (e.g. 32ABCDE1234F1Z9)";
  if (gstinCheckChar(g.slice(0, 14)) !== g[14]) {
    return "GSTIN check digit does not match — please re-check the number";
  }
  if (stateCode && g.slice(0, 2) !== stateCode) {
    return `GSTIN starts with ${g.slice(0, 2)} but the selected state is ${stateCode}`;
  }
  return null;
}

export function fssaiError(value: string): string | null {
  const v = value.replace(/\s+/g, "");
  if (!v) return null;
  return /^\d{14}$/.test(v) ? null : "FSSAI licence number must be exactly 14 digits";
}

export function upiVpaError(value: string): string | null {
  const v = value.trim();
  if (!v) return null;
  return /^[A-Za-z0-9.\-_]{2,256}@[A-Za-z][A-Za-z0-9.\-]{1,63}$/.test(v)
    ? null
    : "UPI ID looks wrong (e.g. shopname@okaxis)";
}

export function pincodeError(value: string): string | null {
  const v = value.replace(/\s+/g, "");
  if (!v) return null;
  return /^[1-9]\d{5}$/.test(v) ? null : "PIN code must be 6 digits";
}

/** Server `error.details` → `{ field: message }` (validation_error responses). */
export function fieldErrorsFrom(details: unknown): Record<string, string> {
  if (!details || typeof details !== "object") return {};
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(details as Record<string, unknown>)) {
    if (typeof v === "string") out[k] = v;
    else if (Array.isArray(v) && typeof v[0] === "string") out[k] = v[0];
  }
  return out;
}

/**
 * One-line example under the "Menu prices include GST" switch (tax-profile.md § Tax-inclusive
 * prices), on a 100 item at the regime's usual rate. Same back-out maths as the server
 * (billing.md § Tax maths 6b): each GST half = round(price × rate/2 ÷ (100 + rate)).
 */
export function taxPricingExample({
  inclusive,
  regime,
  currency,
}: {
  inclusive: boolean;
  regime: TaxRegime | string | undefined;
  currency: string;
}): string {
  if (regime === "composition") {
    return "Composition shops charge no GST, so bills show the menu price either way.";
  }
  if (regime === "unregistered") {
    return "Shops that are not GST registered charge no GST, so bills show the menu price either way.";
  }
  const money = (v: number) => formatMenuMoney(v, currency);
  const tax = (currency || "INR").toUpperCase() === "INR" ? "GST" : "tax";
  const rate = regime === "specified_premises" ? 18 : 5;
  if (!inclusive) {
    return `${tax} is added on top: a ${money(100)} item bills ${money(100 + rate)} at ${rate}% ${tax}.`;
  }
  const halfPaise = Math.round((10000 * rate) / 2 / (100 + rate));
  return `The customer pays the menu price: a ${money(100)} item bills ${money(100)}, of which ${formatCurrency(
    (2 * halfPaise) / 100,
    currency,
  )} is ${rate}% ${tax}.`;
}
