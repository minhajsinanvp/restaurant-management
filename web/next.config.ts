import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV === "development";

/**
 * One id per build: names the service-worker version (`/sw.js?v=<id>`), Sentry's
 * `release`, and Next's own BUILD_ID. The deploy passes NEXT_PUBLIC_BUILD_ID = the web/ tree
 * hash ("w…", so an unchanged web/ reuses the cached image); otherwise a timestamp. Stored back in process.env so Next's build
 * workers (forked after this file loads) inline the same value.
 */
const buildId = (process.env.NEXT_PUBLIC_BUILD_ID ||
  process.env.MEELMATE_BUILD_ID ||
  `t${Date.now().toString(36)}`)
  .trim()
  .replace(/[^A-Za-z0-9._-]/g, "-")
  .slice(0, 64);
process.env.MEELMATE_BUILD_ID = buildId;
process.env.NEXT_PUBLIC_BUILD_ID = buildId;

/**
 * Deploys on the 1-CPU droplet set SKIP_BUILD_CHECKS=1 (scripts/ci/deploy_staging.sh): the type
 * check and lint inside `next build` already ran on the dev machine before the push
 * (docs/v2/TESTING.md), and they are minutes of the deploy there. A real compile error still
 * fails the build. Unset everywhere else, so local / other builds keep Next's checks.
 */
const skipBuildChecks = process.env.SKIP_BUILD_CHECKS === "1";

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

/** `https://<key>@o1.ingest.sentry.io/123` → `https://o1.ingest.sentry.io` (null when unset). */
function sentryIngestOrigin(dsn: string | undefined): string | null {
  const origin = originOf(dsn);
  if (!origin) return null;
  try {
    return new URL(dsn!.trim()).username ? origin : null;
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
 * - Sentry ingest origin, only when NEXT_PUBLIC_SENTRY_DSN is set (lib/monitoring).
 */
function buildCsp(): string {
  const apiOrigin =
    originOf(process.env.NEXT_PUBLIC_API_BASE) ??
    (isDev ? "http://localhost:8000" : null);
  const sentryOrigin = sentryIngestOrigin(process.env.NEXT_PUBLIC_SENTRY_DSN);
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
    "connect-src": uniq([
      "'self'",
      ...apiSources,
      ...(sentryOrigin ? [sentryOrigin] : []),
      ...(isDev ? ["ws:", "wss:"] : []),
    ]),
    "media-src": "'self'",
    "object-src": "'none'",
    "base-uri": "'self'",
    "form-action": "'self'",
    "frame-ancestors": "'none'",
    "frame-src": "'none'",
    // Service worker (public/sw.js) and web app manifests are same-origin only.
    "worker-src": "'self'",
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
  env: { NEXT_PUBLIC_BUILD_ID: buildId },
  generateBuildId: async () => buildId,
  eslint: { ignoreDuringBuilds: skipBuildChecks },
  typescript: { ignoreBuildErrors: skipBuildChecks },
  async headers() {
    return [
      { source: "/:path*", headers: securityHeaders },
      {
        // Always revalidate the worker script and the offline page (proxies / CDNs included).
        source: "/sw.js",
        headers: [
          { key: "Cache-Control", value: "no-cache, no-store, must-revalidate" },
          { key: "Service-Worker-Allowed", value: "/" },
        ],
      },
      {
        source: "/offline.html",
        headers: [{ key: "Cache-Control", value: "no-cache" }],
      },
    ];
  },
};

export default nextConfig;
