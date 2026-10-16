/**
 * PWA constants and pure helpers (docs/v2/types/pwa.md).
 * Kept free of browser globals so manifest.ts (server) and tests can import it.
 */

/** POS chrome colour (`--ink` in app/pos/globals.css). */
export const PWA_THEME_COLOR = "#12140f";
export const PWA_BACKGROUND = "#12140f";

export const PWA_ICONS = [
  { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
  { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
  { src: "/icons/maskable-192.png", sizes: "192x192", type: "image/png", purpose: "maskable" },
  { src: "/icons/maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
] as const;

/** Build id inlined by next.config.ts; "dev" under `next dev` / tests. */
export const BUILD_ID: string = process.env.NEXT_PUBLIC_BUILD_ID || "dev";

/** Service worker URL. The build id in the query makes every deploy a new worker. */
export function serviceWorkerUrl(buildId: string = BUILD_ID): string {
  return `/sw.js?v=${encodeURIComponent(buildId)}`;
}

/**
 * Register only in production builds, and never when the kill switch
 * `NEXT_PUBLIC_DISABLE_SW=1` is baked in (that build unregisters instead).
 */
export function swMode(
  nodeEnv: string | undefined = process.env.NODE_ENV,
  disabled: string | undefined = process.env.NEXT_PUBLIC_DISABLE_SW,
): "register" | "unregister" | "off" {
  if (disabled === "1" || disabled === "true") return "unregister";
  return nodeEnv === "production" ? "register" : "off";
}

/** POS / KDS document paths the worker keeps for offline reloads. */
export function isShellPath(pathname: string): boolean {
  return (
    pathname === "/pos" ||
    pathname.startsWith("/pos/") ||
    pathname === "/kds" ||
    pathname.startsWith("/kds/")
  );
}

/**
 * Same-origin resources worth handing to the worker after first load (the page
 * loaded before the worker controlled it, so these went straight to the network).
 */
export function warmableResourceUrls(entries: readonly string[], origin: string): string[] {
  const out = new Set<string>();
  for (const raw of entries) {
    let url: URL;
    try {
      url = new URL(raw, origin);
    } catch {
      continue;
    }
    if (url.origin !== origin) continue;
    if (url.pathname.startsWith("/_next/static/")) out.add(url.pathname);
    else if (url.pathname === "/_next/image") {
      const src = url.searchParams.get("url") || "";
      if (src.startsWith("/brand/") || src.startsWith("/icons/")) out.add(url.pathname + url.search);
    } else if (url.pathname.startsWith("/brand/") || url.pathname.startsWith("/icons/")) {
      out.add(url.pathname);
    }
  }
  return [...out];
}
