/**
 * Parcel contact (takeaway-tokens.md § Parcel contact): the customer's name + phone on a
 * takeaway so staff can call when it is ready. Optional; printed under the token.
 * Same rules as the server (`apps/orders/contact.py`). Pure helpers (no API calls).
 */
export const PARCEL_NAME_MAX = 64;
export const PHONE_MESSAGE = "Enter a phone number (5 to 15 digits).";

export type ParcelContact = { name: string; phone: string };
export const NO_CONTACT: ParcelContact = { name: "", phone: "" };

/** Anything carrying the two API keys (Order, UnpaidBill, OpenOrder). */
export type HasContact = { parcel_name?: string | null; parcel_phone?: string | null };

const PHONE_RE = /^\+?\d+(?:[ -]\d+)*$/;

function squeeze(value: string | null | undefined): string {
  return (value ?? "").split(/\s+/).filter(Boolean).join(" ");
}

/** null when fine ("" is fine: the phone is optional). */
export function phoneError(raw: string): string | null {
  const phone = squeeze(raw);
  if (!phone) return null;
  const digits = phone.replace(/\D/g, "").length;
  return PHONE_RE.test(phone) && digits >= 5 && digits <= 15 ? null : PHONE_MESSAGE;
}

/** The API body (spaces squeezed). */
export function contactBody(c: ParcelContact): { parcel_name: string; parcel_phone: string } {
  return { parcel_name: squeeze(c.name).slice(0, PARCEL_NAME_MAX), parcel_phone: squeeze(c.phone) };
}

export function hasContact(c: ParcelContact | HasContact | null | undefined): boolean {
  if (!c) return false;
  if ("name" in c) return !!(squeeze(c.name) || squeeze(c.phone));
  return !!(squeeze(c.parcel_name) || squeeze(c.parcel_phone));
}

export function contactFrom(x: HasContact | null | undefined): ParcelContact {
  return { name: x?.parcel_name ?? "", phone: x?.parcel_phone ?? "" };
}

/** "Rahul · 98470 12345", "Rahul", "98470 12345" or "". */
export function contactText(x: HasContact | null | undefined): string {
  return [squeeze(x?.parcel_name), squeeze(x?.parcel_phone)].filter(Boolean).join(" · ");
}

/** `tel:+919847012345` (digits and a leading +), or "" when there is no phone. */
export function telHref(phone: string | null | undefined): string {
  const p = squeeze(phone);
  if (!p) return "";
  const digits = p.replace(/\D/g, "");
  return digits ? `tel:${p.startsWith("+") ? "+" : ""}${digits}` : "";
}

/**
 * Search box on Unpaid bills / Open orders: the name (any part), the phone's digits (any part,
 * spaces ignored) or the exact token number. Empty query matches everything.
 */
export function matchesContactSearch(
  query: string,
  row: HasContact & { token_number?: number | null; label?: string | null },
): boolean {
  const q = squeeze(query).toLowerCase();
  if (!q) return true;
  const digits = q.replace(/\D/g, "");
  if (digits && digits === q.replace(/[\s+-]/g, "")) {
    if (row.token_number != null && String(row.token_number) === digits) return true;
    const phone = (row.parcel_phone ?? "").replace(/\D/g, "");
    return digits.length >= 3 && phone.includes(digits);
  }
  return (
    squeeze(row.parcel_name).toLowerCase().includes(q) || squeeze(row.label).toLowerCase().includes(q)
  );
}
