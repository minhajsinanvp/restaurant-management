import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV === "development";

/** Origin (scheme://host[:port]) of an absolute URL, or null for relative / invalid. */
function originOf(url: string | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url.trim());
    return u.protocol === "http:" || u.protocol === "https:" ? u.origin : null;
  } catch {
    return null;
  }
}

/**
 * Sources the browser may talk to / load images from, derived at build time:
 * - API origin from NEXT_PUBLIC_API_BASE (same-origin `/api/v1` when unset in prod;
 *   127.0.0.1:8000 in `next dev`, matching lib/apiCore.ts).
 * - Cafe subdomains of NEXT_PUBLIC_TENANT_BASE_DOMAIN (or meelmate.in) for
 *   tenant-host API / media.
 */
function buildCsp(): string {
  const apiOrigin =
    originOf(process.env.NEXT_PUBLIC_API_BASE) ??
    (isDev ? "http://127.0.0.1:8000" : null);
  const tenantBase =
    process.env.NEXT_PUBLIC_TENANT_BASE_DOMAIN?.trim().replace(/^\./, "").toLowerCase() ||
    "meelmate.in";

  const apiSources = [apiOrigin, `https://*.${tenantBase}`, `https://${tenantBase}`].filter(
    (s): s is string => !!s,
  );
  if (isDev) {
    // localhost vs 127.0.0.1 are different origins; allow both for local API.
    apiSources.push("http://localhost:8000", "http://127.0.0.1:8000");
  }
  const uniq = (xs: string[]) => [...new Set(xs)].join(" ");

  const directives: Record<string, string> = {
    "default-src": "'self'",
    // Next.js App Router injects inline bootstrap scripts; without nonces
    // (which force dynamic rendering) 'unsafe-inline' is required. Dev needs eval for HMR.
    "script-src": `'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
    // React SSR emits style="" attributes; plain CSS files otherwise.
    "style-src": "'self' 'unsafe-inline'",
    // Self-hosted @fontsource woff2 files (bundled under /_next/static).
    "font-src": "'self' data:",
    // /brand/* assets, API /media/ uploads, data:/blob: previews.
    "img-src": uniq(["'self'", "data:", "blob:", ...apiSources]),
    "connect-src": uniq(["'self'", ...apiSources, ...(isDev ? ["ws:", "wss:"] : [])]),
    "media-src": "'self'",
    "object-src": "'none'",
    "base-uri": "'self'",
    "form-action": "'self'",
    "frame-ancestors": "'none'",
    "frame-src": "'none'",
    "worker-src": "'self' blob:",
    "manifest-src": "'self'",
  };
  return Object.entries(directives)
    .map(([k, v]) => `${k} ${v}`)
    .join("; ");
}

const securityHeaders = [
  { key: "Content-Security-Policy", value: buildCsp() },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "X-Frame-Options", value: "DENY" },
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=()",
  },
  ...(isDev
    ? []
    : [
        {
          key: "Strict-Transport-Security",
          // No `preload` yet — that is a one-way commitment for the apex domain.
          value: "max-age=31536000; includeSubDomains",
        },
      ]),
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  output: "standalone",
  poweredByHeader: false,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
