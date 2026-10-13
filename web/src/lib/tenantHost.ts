/** Tenant subdomain helpers — `{slug}.meelmate.in` vs apex hub. */

const RESERVED = new Set([
  "www",
  "api",
  "pos",
  "admin",
  "kds",
  "superadmin",
  "mail",
  "smtp",
  "ftp",
  "cdn",
  "static",
  "assets",
  "app",
  "staging",
  "dev",
  "test",
  "platform",
  "danvelo",
  "meelmate",
]);

export function tenantBaseDomain(hostname?: string): string | null {
  const fromEnv = process.env.NEXT_PUBLIC_TENANT_BASE_DOMAIN?.trim().replace(/^\./, "");
  if (fromEnv) return fromEnv.toLowerCase();
  const host = (hostname ?? (typeof window !== "undefined" ? window.location.hostname : ""))
    .split(":")[0]
    .toLowerCase();
  if (!host) return null;
  if (host === "meelmate.in" || host.endsWith(".meelmate.in")) return "meelmate.in";
  return null;
}

/** Cafe slug from hostname, or null on apex / localhost / reserved. */
export function tenantSlugFromHost(hostname?: string): string | null {
  const host = (hostname ?? (typeof window !== "undefined" ? window.location.hostname : ""))
    .split(":")[0]
    .toLowerCase();
  const base = tenantBaseDomain(host);
  if (!host || !base) return null;
  if (host === base || host === `www.${base}`) return null;
  const suffix = `.${base}`;
  if (!host.endsWith(suffix)) return null;
  const label = host.slice(0, -suffix.length);
  if (!label || label.includes(".") || RESERVED.has(label)) return null;
  return label;
}

/** True when UI is served on a cafe subdomain (hide shop-code field). */
export function isTenantHost(): boolean {
  return tenantSlugFromHost() != null;
}

/** Production cafe origin, or null when subdomains are not configured (local). */
export function tenantOrigin(slug: string): string | null {
  const base = tenantBaseDomain();
  if (!base) return null;
  const clean = slug.trim().toLowerCase();
  if (!clean || RESERVED.has(clean)) return null;
  if (typeof window !== "undefined") {
    const host = window.location.hostname.toLowerCase();
    // Local / non-prod: never force a cross-origin jump
    if (host === "localhost" || host === "127.0.0.1") return null;
  }
  const proto =
    typeof window !== "undefined" && window.location.protocol === "http:" ? "http" : "https";
  return `${proto}://${clean}.${base}`;
}

/**
 * Session handoff (docs/v2/types/auth.md § Session handoff).
 *
 * The URL only ever carries a one-time, 60-second server code in the fragment —
 * `#mmcode=<code>&shop=<slug>` — never the auth token. The target login page
 * strips it immediately (`takeHandoffCode`) and redeems it via `lib/handoff.ts`.
 */
const CODE_PARAM = "mmcode";
const LEGACY_HANDOFF_PREFIX = "mmhandoff=";

export type HandoffArrival = { code: string; slug: string | null };

function stripHash(): void {
  history.replaceState(history.state, "", window.location.pathname + window.location.search);
}

/**
 * Read-and-strip a `#mmcode=` handoff fragment. A legacy `#mmhandoff=` (token in
 * URL) fragment is stripped and ignored — it is never trusted.
 */
export function takeHandoffCode(): HandoffArrival | null {
  if (typeof window === "undefined") return null;
  const hash = window.location.hash.replace(/^#/, "");
  if (!hash) return null;
  if (hash.startsWith(LEGACY_HANDOFF_PREFIX)) {
    stripHash();
    return null;
  }
  const params = new URLSearchParams(hash);
  const code = params.get(CODE_PARAM);
  if (!code) return null;
  stripHash();
  const shop = (params.get("shop") || "").trim().toLowerCase();
  return { code, slug: shop || null };
}

/** `<origin><path>#mmcode=…&shop=…` (fragment: never sent to servers or logged). */
export function handoffUrl(origin: string, path: string, code: string, slug: string): string {
  const frag = new URLSearchParams({ [CODE_PARAM]: code, shop: slug });
  return `${origin}${path}#${frag.toString()}`;
}

/**
 * Navigate (or point an already-opened tab) to a handoff URL. Opening the tab
 * before the async code request keeps popup blockers happy; pass it as `target`.
 */
export function navigateToHandoff(
  url: string,
  opts?: { newTab?: boolean; target?: Window | null },
): void {
  const tab = opts?.target && !opts.target.closed ? opts.target : null;
  if (tab) {
    tab.location.href = url;
    return;
  }
  if (opts?.newTab) {
    window.open(url, "_blank", "noopener,noreferrer");
    return;
  }
  window.location.assign(url);
}

/**
 * After apex login: jump to the cafe origin with a one-time handoff code, or stay
 * (local / no subdomains). Returns true if a cross-origin redirect was started.
 */
export function redirectToTenantApp(
  slug: string,
  path: string,
  code: string | null,
  opts?: { newTab?: boolean; target?: Window | null },
): boolean {
  const origin = tenantOrigin(slug);
  if (!origin) return false;
  // No code (request failed): land on the cafe login page; user signs in again.
  const url = code ? handoffUrl(origin, path, code, slug) : `${origin}${path}`;
  navigateToHandoff(url, opts);
  return true;
}
