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

export type SessionHandoff = {
  slug: string;
  token: string;
  user: unknown;
  branchId?: string | null;
};

const HANDOFF_PREFIX = "mmhandoff=";

/** Encode session for cross-subdomain redirect (hash fragment). */
export function encodeSessionHandoff(payload: SessionHandoff): string {
  const json = JSON.stringify(payload);
  const b64 =
    typeof window !== "undefined"
      ? btoa(unescape(encodeURIComponent(json)))
      : Buffer.from(json, "utf8").toString("base64");
  return `${HANDOFF_PREFIX}${b64}`;
}

/** Read and clear handoff from location.hash. */
export function consumeSessionHandoff(): SessionHandoff | null {
  if (typeof window === "undefined") return null;
  const hash = window.location.hash.replace(/^#/, "");
  if (!hash.startsWith(HANDOFF_PREFIX)) return null;
  try {
    const b64 = hash.slice(HANDOFF_PREFIX.length);
    const json = decodeURIComponent(escape(atob(b64)));
    const data = JSON.parse(json) as SessionHandoff;
    if (!data?.slug || !data?.token || !data?.user) return null;
    history.replaceState(null, "", window.location.pathname + window.location.search);
    return data;
  } catch {
    return null;
  }
}

/**
 * After apex login: jump to cafe origin with handoff, or stay (local).
 * Returns true if a cross-origin redirect was started.
 */
export function redirectToTenantApp(
  slug: string,
  path: string,
  handoff: SessionHandoff,
  opts?: { newTab?: boolean; target?: Window | null },
): boolean {
  const origin = tenantOrigin(slug);
  if (!origin) return false;
  const url = `${origin}${path}#${encodeSessionHandoff(handoff)}`;
  if (opts?.newTab || opts?.target) {
    const tab = opts.target && !opts.target.closed ? opts.target : null;
    if (tab) {
      tab.location.href = url;
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
    return true;
  }
  window.location.assign(url);
  return true;
}
