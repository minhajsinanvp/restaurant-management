/**
 * Shop public page (`{slug}.meelmate.in/`) — contract: docs/v2/types/shop-page.md.
 * Pure helpers shared by the server-rendered page (`app/shop/page.tsx`) and the
 * Admin → Shop profile → Public page editor. No React, no Next imports: unit-tested.
 */

import { formatMenuMoney } from "@/lib/money";
import type { PublicPageSettings } from "@/lib/shopProfile";
import { tenantBaseDomain, tenantSlugFromHost } from "@/lib/tenantHost";

export type ShopPageVariant = { name: string; price: string | null };

export type ShopPageItem = {
  slug: string;
  name: string;
  description: string;
  is_veg: boolean | null;
  price: string | null;
  variants: ShopPageVariant[];
  image_url: string | null;
};

export type ShopPageCategory = { slug: string; name: string; items: ShopPageItem[] };

/** `GET /api/v1/public/shop-page/` → `data`. */
export type ShopPageData = {
  slug: string;
  name: string;
  tagline: string;
  about: string;
  hours: string;
  instagram_handle: string | null;
  instagram_url: string | null;
  maps_url: string | null;
  phone: string;
  address_lines: string[];
  fssai_license: string;
  currency_code: string;
  accent: string | null;
  show_prices: boolean;
  categories: ShopPageCategory[];
};

/* ------------------------------------------------------------------ slug & API base */

const SLUG_RE = /^[a-z0-9](?:[a-z0-9-]{0,62})$/;

/** A shop code safe to send as `X-Tenant-Slug`, or null. */
export function normalizeShopSlug(raw: string | string[] | null | undefined): string | null {
  const value = (Array.isArray(raw) ? raw[0] : raw)?.trim().toLowerCase() ?? "";
  return SLUG_RE.test(value) ? value : null;
}

export type ShopPageTarget = {
  slug: string | null;
  /** True on `{slug}.meelmate.in` (the `?slug=` preview param is then ignored). */
  onShopHost: boolean;
};

/** Which shop to show: the host subdomain wins; `?slug=` previews on localhost / apex. */
export function resolveShopTarget(
  host: string | null | undefined,
  querySlug: string | string[] | null | undefined,
): ShopPageTarget {
  const fromHost = host ? tenantSlugFromHost(host) : null;
  if (fromHost) return { slug: fromHost, onShopHost: true };
  return { slug: normalizeShopSlug(querySlug), onShopHost: false };
}

/**
 * Absolute API base for server-side fetches: the server-only `API_INTERNAL_BASE` when set,
 * else the public base. A relative base (`/api/v1`, same-origin proxy) is unusable from the
 * Next server, so it yields null.
 */
export function serverApiBase(internal: string | undefined, publicBase: string): string | null {
  for (const raw of [internal, publicBase]) {
    const value = raw?.trim().replace(/\/+$/, "");
    if (value && /^https?:\/\//i.test(value)) return value;
  }
  return null;
}

/** `https://{slug}.{base}/` when the request came in on a shop host, else null. */
export function shopCanonicalUrl(slug: string, host: string | null | undefined): string | null {
  const base = host ? tenantBaseDomain(host) : null;
  return base ? `https://${slug}.${base}/` : null;
}

/* ------------------------------------------------------------------ payload */

function str(v: unknown): string {
  return typeof v === "string" ? v : "";
}

function strOrNull(v: unknown): string | null {
  return typeof v === "string" && v ? v : null;
}

function arr(v: unknown): unknown[] {
  return Array.isArray(v) ? v : [];
}

function rec(v: unknown): Record<string, unknown> {
  return v && typeof v === "object" ? (v as Record<string, unknown>) : {};
}

function httpsOrNull(v: unknown): string | null {
  const s = strOrNull(v);
  return s && /^https?:\/\//i.test(s) ? s : null;
}

/** Defensive parse of the endpoint `data` (older / partial APIs): null when unusable. */
export function parseShopPage(raw: unknown): ShopPageData | null {
  const d = rec(raw);
  const name = str(d.name).trim();
  if (!name) return null;
  return {
    slug: str(d.slug),
    name,
    tagline: str(d.tagline).trim(),
    about: str(d.about).trim(),
    hours: str(d.hours).trim(),
    instagram_handle: strOrNull(d.instagram_handle),
    instagram_url: httpsOrNull(d.instagram_url),
    maps_url: httpsOrNull(d.maps_url),
    phone: str(d.phone).trim(),
    address_lines: arr(d.address_lines).filter((l): l is string => typeof l === "string" && !!l.trim()),
    fssai_license: str(d.fssai_license).trim(),
    currency_code: str(d.currency_code) || "INR",
    accent: normalizeAccent(d.accent),
    show_prices: d.show_prices !== false,
    categories: arr(d.categories)
      .map((c) => {
        const cat = rec(c);
        return {
          slug: str(cat.slug),
          name: str(cat.name),
          items: arr(cat.items).map((i) => {
            const it = rec(i);
            return {
              slug: str(it.slug),
              name: str(it.name),
              description: str(it.description).trim(),
              is_veg: typeof it.is_veg === "boolean" ? it.is_veg : null,
              price: strOrNull(it.price),
              variants: arr(it.variants).map((v) => {
                const vr = rec(v);
                return { name: str(vr.name), price: strOrNull(vr.price) };
              }),
              image_url: httpsOrNull(it.image_url),
            };
          }),
        };
      })
      .filter((c) => c.name && c.items.length > 0),
  };
}

/** `cat-<slug>` anchor id for a category chip (falls back to its position). */
export function categoryAnchor(category: Pick<ShopPageCategory, "slug">, index: number): string {
  const clean = category.slug.toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "");
  return `cat-${clean || index + 1}`;
}

/** Item price for the menu ("₹140"), or null when prices are hidden / missing. */
export function itemPrice(price: string | null, currency: string, showPrices: boolean): string | null {
  if (!showPrices || price == null || price === "") return null;
  return formatMenuMoney(price, currency);
}

/** "Valamboor" from ["…", "Valamboor - 679325"]; else the first address line; else "". */
export function shopPlace(addressLines: string[]): string {
  const last = addressLines[addressLines.length - 1] ?? "";
  const m = /^(.+?)\s+-\s+\d{4,10}$/.exec(last.trim());
  if (m) return m[1].trim();
  return (addressLines[0] ?? "").trim();
}

function truncate(text: string, max: number): string {
  const flat = text.replace(/\s+/g, " ").trim();
  if (flat.length <= max) return flat;
  const cut = flat.slice(0, max - 1);
  const space = cut.lastIndexOf(" ");
  return `${(space > max / 2 ? cut.slice(0, space) : cut).replace(/[\s,.;:–—-]+$/, "")}…`;
}

export function shopPageTitle(d: Pick<ShopPageData, "name" | "address_lines">): string {
  const place = shopPlace(d.address_lines);
  return place ? `${d.name} — ${place}` : d.name;
}

export function shopPageDescription(d: Pick<ShopPageData, "name" | "tagline" | "about">): string {
  if (d.tagline && d.about) return truncate(`${d.tagline}. ${d.about}`, 160);
  if (d.tagline || d.about) return truncate(d.tagline || d.about, 160);
  return `${d.name}: menu, opening hours and directions.`;
}

/** `tel:` href (digits and a leading +), or null when there is nothing to dial. */
export function telHref(phone: string): string | null {
  const trimmed = phone.trim();
  const digits = trimmed.replace(/[^\d]/g, "");
  if (digits.length < 5) return null;
  return `tel:${trimmed.startsWith("+") ? "+" : ""}${digits}`;
}

/* ------------------------------------------------------------------ JSON-LD */

type Json = string | number | boolean | null | Json[] | { [key: string]: Json };

/** schema.org `Restaurant` (with a `Menu`) for the inline JSON-LD block. */
export function shopJsonLd(d: ShopPageData, url: string | null): Record<string, Json> {
  const ld: Record<string, Json> = {
    "@context": "https://schema.org",
    "@type": "Restaurant",
    name: d.name,
  };
  if (url) {
    ld["@id"] = url;
    ld.url = url;
  }
  const description = d.tagline || d.about;
  if (description) ld.description = truncate(description, 300);
  if (d.address_lines.length) {
    const last = d.address_lines[d.address_lines.length - 1];
    const m = /^(.+?)\s+-\s+(\d{4,10})$/.exec(last.trim());
    const street = m ? d.address_lines.slice(0, -1) : d.address_lines;
    const address: Record<string, Json> = { "@type": "PostalAddress" };
    if (street.length) address.streetAddress = street.join(", ");
    if (m) {
      address.addressLocality = m[1].trim();
      address.postalCode = m[2];
    }
    ld.address = address;
  }
  if (d.phone) ld.telephone = d.phone;
  if (d.maps_url) ld.hasMap = d.maps_url;
  if (d.instagram_url) ld.sameAs = [d.instagram_url];
  if (d.categories.length) {
    if (url) ld.menu = `${url}#menu`;
    ld.hasMenu = {
      "@type": "Menu",
      hasMenuSection: d.categories.map((c) => ({
        "@type": "MenuSection",
        name: c.name,
        hasMenuItem: c.items.map((i) => {
          const item: Record<string, Json> = { "@type": "MenuItem", name: i.name };
          if (i.description) item.description = i.description;
          if (i.image_url) item.image = i.image_url;
          if (i.is_veg === true) item.suitableForDiet = "https://schema.org/VegetarianDiet";
          const offers = (i.variants.length ? i.variants : [{ name: "", price: i.price }])
            .filter((v) => d.show_prices && v.price)
            .map((v) => {
              const offer: Record<string, Json> = {
                "@type": "Offer",
                price: v.price,
                priceCurrency: d.currency_code,
              };
              if (v.name) offer.name = v.name;
              return offer;
            });
          if (offers.length) item.offers = offers.length === 1 ? offers[0] : offers;
          return item;
        }),
      })),
    };
  }
  return ld;
}

/** JSON for a `<script type="application/ld+json">` body: `<` escaped so it can't close the tag. */
export function jsonLdScript(ld: Record<string, Json>): string {
  return JSON.stringify(ld).replace(/</g, "\\u003c");
}

/* ------------------------------------------------------------------ accent theme */

/** Warm coffee brown used when the shop has not picked a colour. */
export const DEFAULT_SHOP_ACCENT = "#6B3F24";

const ACCENT_RE = /^#[0-9A-Fa-f]{6}$/;

/** `#rrggbb` → `#RRGGBB`; anything else → null. */
export function normalizeAccent(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const v = value.trim();
  return ACCENT_RE.test(v) ? v.toUpperCase() : null;
}

type Rgb = [number, number, number];

function hexToRgb(hex: string): Rgb {
  const n = Number.parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function rgbToHex([r, g, b]: Rgb): string {
  return `#${[r, g, b].map((c) => Math.round(c).toString(16).padStart(2, "0")).join("").toUpperCase()}`;
}

function channel(c: number): number {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
}

function luminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex);
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

/** WCAG contrast ratio between two `#RRGGBB` colours (1…21). */
export function contrastRatio(a: string, b: string): number {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

function mix(hex: string, toward: string, amount: number): string {
  const a = hexToRgb(hex);
  const b = hexToRgb(toward);
  return rgbToHex([0, 1, 2].map((i) => a[i] + (b[i] - a[i]) * amount) as Rgb);
}

/** Step `hex` toward `toward` until it reaches `ratio` against `against`. */
function untilContrast(hex: string, toward: string, against: string, ratio: number): string {
  for (let step = 0; step <= 20; step += 1) {
    const candidate = mix(hex, toward, step / 20);
    if (contrastRatio(candidate, against) >= ratio) return candidate;
  }
  return toward;
}

/** Page backgrounds the link colour must read on (kept in sync with styles/shop-page.css). */
export const SHOP_BG_LIGHT = "#FBF6EE";
export const SHOP_SURFACE_DARK = "#241B15";
const ON_LIGHT = "#FFFFFF";
const ON_DARK = "#1A120C";

export type ShopTheme = {
  /** The brand colour as chosen (decorative uses: rules, active chips). */
  accent: string;
  /** Hero / button fill: the accent, darkened only if no text colour reads on it. */
  accentBg: string;
  /** Text on `accentBg` (≥ 4.5:1). */
  onAccent: string;
  /** `accentBg` moved away from `onAccent` (hero gradient: contrast only goes up). */
  accentDeep: string;
  /** Accent for text links on the light page (≥ 4.5:1). */
  linkLight: string;
  /** Accent for text links on the dark page (≥ 4.5:1). */
  linkDark: string;
};

/** Accessible colour set derived from a shop accent (null → default coffee brown). */
export function shopTheme(accent: string | null): ShopTheme {
  const base = normalizeAccent(accent) ?? DEFAULT_SHOP_ACCENT;
  let accentBg = base;
  let onAccent = ON_LIGHT;
  if (contrastRatio(base, ON_LIGHT) < 4.5) {
    if (contrastRatio(base, ON_DARK) >= 4.5) onAccent = ON_DARK;
    else accentBg = untilContrast(base, "#000000", ON_LIGHT, 4.5);
  }
  return {
    accent: base,
    accentBg,
    onAccent,
    accentDeep: mix(accentBg, onAccent === ON_LIGHT ? "#000000" : "#FFFFFF", 0.22),
    linkLight: untilContrast(base, "#000000", SHOP_BG_LIGHT, 4.5),
    linkDark: untilContrast(base, "#FFFFFF", SHOP_SURFACE_DARK, 4.5),
  };
}

/** CSS custom properties for the page root's inline style. */
export function shopThemeVars(accent: string | null): Record<string, string> {
  const t = shopTheme(accent);
  return {
    "--shop-accent": t.accent,
    "--shop-accent-bg": t.accentBg,
    "--shop-on-accent": t.onAccent,
    "--shop-accent-deep": t.accentDeep,
    "--shop-link-light": t.linkLight,
    "--shop-link-dark": t.linkDark,
  };
}

/* ------------------------------------------------------------------ admin editor */

const IG_URL_RE = /^(?:https?:\/\/)?(?:www\.)?instagram\.com\/([^/?#]+)\/?(?:[?#].*)?$/i;
const IG_HANDLE_RE = /^[A-Za-z0-9._]{1,30}$/;

/** Handle from "@shop", "shop" or an instagram.com URL (mirrors backend shop_page.py). */
export function instagramHandle(raw: string): string {
  let value = raw.trim();
  const m = IG_URL_RE.exec(value);
  if (m) value = m[1];
  return value.replace(/^@+/, "");
}

export function instagramError(raw: string): string | null {
  const handle = instagramHandle(raw);
  if (!handle) return null;
  return IG_HANDLE_RE.test(handle) ? null : "Instagram handle: letters, numbers, . and _ only (max 30)";
}

export function mapsUrlError(raw: string): string | null {
  const v = raw.trim();
  if (!v) return null;
  if (v.length > 500) return "Max 500 characters";
  return /^https:\/\//i.test(v) ? null : "Map link must start with https://";
}

export const PUBLIC_PAGE_LIMITS = { tagline: 120, about: 600, hours: 80, maps_url: 500 } as const;

/** The editable page content (everything except the `enabled` switch). */
export type PublicPageDraft = Omit<PublicPageSettings, "enabled">;
export type PublicPageDraftKey = keyof PublicPageDraft;

export function publicPageDraft(s: PublicPageSettings): PublicPageDraft {
  return {
    tagline: s.tagline ?? "",
    about: s.about ?? "",
    hours: s.hours ?? "",
    instagram: s.instagram ?? "",
    maps_url: s.maps_url ?? "",
    show_prices: s.show_prices !== false,
    accent: normalizeAccent(s.accent) ?? "",
  };
}

/** Inline checks mirroring backend shop_page.py `clean_page_update` (server stays the judge). */
export function publicPageDraftErrors(d: PublicPageDraft): Partial<Record<PublicPageDraftKey, string>> {
  const out: Partial<Record<PublicPageDraftKey, string>> = {};
  for (const key of ["tagline", "about", "hours"] as const) {
    const max = PUBLIC_PAGE_LIMITS[key];
    if (d[key].trim().length > max) out[key] = `Max ${max} characters`;
  }
  const ig = instagramError(d.instagram);
  if (ig) out.instagram = ig;
  const maps = mapsUrlError(d.maps_url);
  if (maps) out.maps_url = maps;
  if (d.accent && !normalizeAccent(d.accent)) out.accent = "Colour must look like #7A3E1D";
  return out;
}

/** Only the keys that differ from what is saved, cleaned the way the server stores them. */
export function publicPageChanges(saved: PublicPageDraft, d: PublicPageDraft): Partial<PublicPageDraft> {
  const next: PublicPageDraft = {
    tagline: d.tagline.trim(),
    about: d.about.trim(),
    hours: d.hours.trim(),
    instagram: instagramHandle(d.instagram),
    maps_url: d.maps_url.trim(),
    show_prices: d.show_prices,
    accent: normalizeAccent(d.accent) ?? "",
  };
  const out: Partial<PublicPageDraft> = {};
  (Object.keys(next) as PublicPageDraftKey[]).forEach((k) => {
    if (next[k] !== saved[k]) (out as Record<string, string | boolean>)[k] = next[k];
  });
  return out;
}

/** `{ "public_page.instagram": "…" }` → `{ instagram: "…" }`; a bare `public_page` error is `general`. */
export function publicPageServerErrors(fields: Record<string, string>): {
  fields: Partial<Record<PublicPageDraftKey | "enabled", string>>;
  general: string | null;
} {
  const out: Partial<Record<PublicPageDraftKey | "enabled", string>> = {};
  let general: string | null = null;
  for (const [key, message] of Object.entries(fields)) {
    if (key === "public_page") general = message;
    else if (key.startsWith("public_page.")) {
      const k = key.slice("public_page.".length);
      if (k === "enabled" || k in PAGE_DRAFT_KEYS) out[k as PublicPageDraftKey | "enabled"] = message;
      else general = general ?? message;
    }
  }
  return { fields: out, general };
}

const PAGE_DRAFT_KEYS: Record<PublicPageDraftKey, true> = {
  tagline: true,
  about: true,
  hours: true,
  instagram: true,
  maps_url: true,
  show_prices: true,
  accent: true,
};

/** Where "View page" points: the shop subdomain when there is one, else the local preview. */
export function publicPageHref(slug: string, origin: string | null): string {
  return origin ? `${origin}/` : `/shop?slug=${encodeURIComponent(slug)}`;
}
