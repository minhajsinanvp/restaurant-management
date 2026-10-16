/**
 * The shop's timezone and currency, cached from `/tenant/me/` so date and money
 * helpers work synchronously on every surface (POS, KDS, admin).
 *
 * One device serves one shop in practice; if two surfaces sign in to different
 * shops, the last `/tenant/me/` response wins.
 */

export type TenantLocale = { slug: string; timezone: string; currency_code: string };

const KEY = "meelmate.tenant_locale";
const DEFAULT_CURRENCY = "INR";

let cached: TenantLocale | null | undefined;

function isValidTimeZone(tz: string): boolean {
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: tz });
    return true;
  } catch {
    return false;
  }
}

function read(): TenantLocale | null {
  if (cached !== undefined) return cached;
  if (typeof window === "undefined") return null;
  cached = null;
  try {
    const raw = localStorage.getItem(KEY);
    if (raw) {
      const v = JSON.parse(raw) as Partial<TenantLocale>;
      if (typeof v.timezone === "string" && typeof v.currency_code === "string") {
        cached = { slug: v.slug ?? "", timezone: v.timezone, currency_code: v.currency_code };
      }
    }
  } catch {
    /* corrupt or blocked storage — fall back to device defaults */
  }
  return cached;
}

/** Store timezone/currency from a `/tenant/me/` response (missing fields are ignored). */
export function rememberTenantLocale(me: {
  slug?: string;
  timezone?: string;
  currency_code?: string;
}): void {
  if (!me.timezone || !me.currency_code || !isValidTimeZone(me.timezone)) return;
  cached = {
    slug: me.slug ?? "",
    timezone: me.timezone,
    currency_code: me.currency_code.toUpperCase(),
  };
  if (typeof window === "undefined") return;
  try {
    localStorage.setItem(KEY, JSON.stringify(cached));
  } catch {
    /* storage full or blocked — the in-memory copy still works this session */
  }
}

/** The device's IANA timezone (used until the shop's is known). */
export function deviceTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** The shop's IANA timezone, else the device's. */
export function tenantTimeZone(): string {
  return read()?.timezone || deviceTimeZone();
}

/** The shop's ISO 4217 currency code, else INR. */
export function tenantCurrency(): string {
  return read()?.currency_code || DEFAULT_CURRENCY;
}

/** Test hook: forget the in-memory copy so the next read hits storage. */
export function resetTenantLocaleCache(): void {
  cached = undefined;
}
