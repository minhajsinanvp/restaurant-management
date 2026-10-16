/*
 * MeelMate service worker (docs/v2/types/pwa.md).
 *
 * Hand-written on purpose (no Workbox): the rules are few and must stay auditable.
 *   - /_next/static/*              cache-first (content-hashed, immutable)
 *   - local brand images           stale-while-revalidate
 *   - navigations under /pos, /kds network-first (4 s), then cached copy, then /offline.html
 *   - other navigations            network, then /offline.html
 *   - EVERYTHING ELSE passes through untouched. API calls (any origin, any /api/ path),
 *     /media/, and any request carrying an Authorization header are NEVER cached:
 *     menu / floor data already live in Dexie (docs/v2/types/offline.md).
 *
 * Versioning: registered as /sw.js?v=<build id>. A new build id is a new worker, whose
 * caches are named after it; older `mm-*` caches are deleted on activate. A new worker
 * waits until the page asks it to take over (the "Update available" prompt).
 */

const VERSION = new URL(self.location.href).searchParams.get("v") || "dev";
const PREFIX = "mm-";
const STATIC_CACHE = `${PREFIX}static-${VERSION}`;
const PAGES_CACHE = `${PREFIX}pages-${VERSION}`;
const ASSETS_CACHE = `${PREFIX}assets-${VERSION}`;
const CURRENT_CACHES = [STATIC_CACHE, PAGES_CACHE, ASSETS_CACHE];

const OFFLINE_URL = "/offline.html";
/** Static POS / KDS routes warmed at install so a cold offline reload still renders. */
const SHELL_ROUTES = [
  "/pos",
  "/pos/login",
  "/pos/floor",
  "/pos/bills",
  "/pos/day",
  "/pos/account",
  "/kds",
  "/kds/login",
  "/kds/board",
  "/kds/account",
];
const CORE_ASSETS = [OFFLINE_URL, "/icons/icon-192.png", "/favicon.ico"];
/** Small same-origin files served stale-while-revalidate. */
const LOCAL_FILES = new Set([OFFLINE_URL, "/favicon.ico", "/manifest.webmanifest"]);
/** Cap on cached visited POS/KDS documents (ticket / receipt URLs add up), on top of SHELL_ROUTES. */
const MAX_PAGES = 60;
const NAV_TIMEOUT_MS = 4000;

function isShellPath(pathname) {
  return (
    pathname === "/pos" ||
    pathname.startsWith("/pos/") ||
    pathname === "/kds" ||
    pathname.startsWith("/kds/")
  );
}

function isLocalAsset(url) {
  if (LOCAL_FILES.has(url.pathname)) return true;
  if (url.pathname.startsWith("/brand/") || url.pathname.startsWith("/icons/")) return true;
  if (url.pathname !== "/_next/image") return false;
  const src = url.searchParams.get("url") || "";
  return src.startsWith("/brand/") || src.startsWith("/icons/");
}

/** Hard rule: requests the worker must never answer from (or write to) a cache. */
function isNeverCache(request, url) {
  if (request.method !== "GET") return true;
  if (request.headers.has("authorization")) return true;
  if (url.origin !== self.location.origin) return true;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/media/")) return true;
  if (url.pathname === "/sw.js") return true;
  return false;
}

/** Only plain, complete, same-origin 200s are cacheable (no redirects, no opaque). */
function isCacheable(response) {
  return (
    !!response &&
    response.status === 200 &&
    response.type === "basic" &&
    !response.redirected
  );
}

/** `/_next/static/...` paths referenced by an HTML document or a CSS file. */
function extractStaticAssets(text) {
  const out = new Set();
  const re = /(?:\/_next\/)?static\/(?:chunks|css|media)\/[A-Za-z0-9_\-./%~[\]@]+?\.(?:js|css|woff2)/g;
  let m;
  while ((m = re.exec(text))) {
    const path = m[0].startsWith("/_next/") ? m[0] : `/_next/${m[0]}`;
    out.add(path);
  }
  return [...out];
}

/** Fonts: only the latin subset files are worth keeping offline. */
function wantedFont(path) {
  return !path.endsWith(".woff2") || /-latin-\d/.test(path);
}

/** In-flight static fetches, so pages warmed together don't download shared chunks twice. */
const inflight = new Map();

async function cacheOneStatic(cache, u) {
  if (await cache.match(u)) return;
  const res = await fetch(u, { credentials: "same-origin" });
  if (!isCacheable(res)) return;
  if (u.endsWith(".css")) {
    const css = await res.clone().text();
    const fonts = extractStaticAssets(css).filter((p) => p.endsWith(".woff2") && wantedFont(p));
    await cacheStatic(fonts);
  }
  await cache.put(u, res);
}

async function cacheStatic(urls) {
  const cache = await caches.open(STATIC_CACHE);
  await Promise.all(
    urls.map((u) => {
      if (!inflight.has(u)) {
        inflight.set(
          u,
          cacheOneStatic(cache, u)
            .catch(() => {
              /* best effort */
            })
            .finally(() => inflight.delete(u)),
        );
      }
      return inflight.get(u);
    }),
  );
}

async function cacheLocal(urls) {
  const cache = await caches.open(ASSETS_CACHE);
  await Promise.all(
    urls.map(async (u) => {
      try {
        if (await cache.match(u)) return;
        const res = await fetch(u, { credentials: "same-origin" });
        if (isCacheable(res)) await cache.put(u, res);
      } catch {
        /* best effort */
      }
    }),
  );
}

/** Drop the oldest visited screens beyond MAX_PAGES; the shell routes are never evicted. */
async function trimPages() {
  const cache = await caches.open(PAGES_CACHE);
  const extra = (await cache.keys()).filter(
    (req) => !SHELL_ROUTES.includes(new URL(req.url).pathname),
  );
  const excess = extra.length - MAX_PAGES;
  for (let i = 0; i < excess; i += 1) await cache.delete(extra[i]);
}

/** Store a document and warm the static assets it references. */
async function storePage(url, response) {
  const html = await response.clone().text();
  const cache = await caches.open(PAGES_CACHE);
  await cache.put(url, response);
  await trimPages();
  await cacheStatic(extractStaticAssets(html).filter(wantedFont));
}

async function warmPage(path) {
  try {
    const url = new URL(path, self.location.origin);
    if (!isShellPath(url.pathname)) return;
    const key = url.href;
    const cache = await caches.open(PAGES_CACHE);
    if (await cache.match(key, { ignoreVary: true })) return;
    const res = await fetch(key, { credentials: "same-origin", redirect: "follow" });
    if (isCacheable(res)) await storePage(key, res);
  } catch {
    /* best effort */
  }
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const assets = await caches.open(ASSETS_CACHE);
      // The offline page is required; the rest is best effort.
      await assets.add(OFFLINE_URL);
      await Promise.all(
        CORE_ASSETS.filter((u) => u !== OFFLINE_URL).map((u) => assets.add(u).catch(() => {})),
      );
      // One page at a time: later pages reuse the chunks the first one cached.
      for (const route of SHELL_ROUTES) await warmPage(route);
    })(),
  );
  // No skipWaiting() here: an update waits for the page's "Reload" click.
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(
        names
          .filter((n) => n.startsWith(PREFIX) && !CURRENT_CACHES.includes(n))
          .map((n) => caches.delete(n)),
      );
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("message", (event) => {
  const data = event.data || {};
  if (data.type === "SKIP_WAITING") {
    self.skipWaiting();
    return;
  }
  if (data.type === "CACHE_URLS" && Array.isArray(data.urls)) {
    const urls = data.urls
      .filter((u) => typeof u === "string")
      .map((u) => new URL(u, self.location.origin))
      .filter((u) => u.origin === self.location.origin);
    const statics = urls
      .filter((u) => u.pathname.startsWith("/_next/static/"))
      .map((u) => u.pathname)
      .filter(wantedFont);
    const images = urls.filter((u) => isLocalAsset(u)).map((u) => u.pathname + u.search);
    event.waitUntil(Promise.all([cacheStatic(statics), cacheLocal(images)]));
    return;
  }
  if (data.type === "CACHE_PAGE" && typeof data.url === "string") {
    event.waitUntil(warmPage(data.url));
  }
});

async function offlineResponse() {
  const cached = await caches.match(OFFLINE_URL, { ignoreVary: true });
  return (
    cached ||
    new Response("<h1>You're offline</h1><p>Reconnect and try again.</p>", {
      status: 503,
      headers: { "Content-Type": "text/html; charset=utf-8" },
    })
  );
}

function timeout(ms) {
  return new Promise((resolve) => setTimeout(() => resolve(null), ms));
}

async function shellNavigation(event) {
  const { request } = event;
  let stored = null;
  const network = fetch(request)
    .then((res) => {
      if (isCacheable(res)) stored = storePage(request.url, res.clone());
      return res;
    })
    .catch(() => null);
  // Keep the worker alive until the fresh copy is stored, even if we answer from cache.
  event.waitUntil(network.then(() => stored));
  const cache = await caches.open(PAGES_CACHE);
  const cached = await cache.match(request.url, { ignoreVary: true });
  if (!cached) return (await network) || offlineResponse();
  // Slow Wi-Fi: give the network a few seconds, then fall back to the cached shell.
  const first = await Promise.race([network, timeout(NAV_TIMEOUT_MS)]);
  // Server down (502 from the proxy) is as good as offline for a cached shell.
  if (first && first.status < 500) return first;
  return cached;
}

async function otherNavigation(request) {
  try {
    return await fetch(request);
  } catch {
    return offlineResponse();
  }
}

async function cacheFirst(event, cacheName) {
  const { request } = event;
  const cache = await caches.open(cacheName);
  const hit = await cache.match(request, { ignoreVary: true });
  if (hit) return hit;
  const res = await fetch(request);
  if (isCacheable(res)) event.waitUntil(cache.put(request, res.clone()));
  return res;
}

async function staleWhileRevalidate(event, cacheName) {
  const { request } = event;
  const cache = await caches.open(cacheName);
  const hit = await cache.match(request, { ignoreVary: true });
  const refresh = fetch(request)
    .then((res) => {
      if (isCacheable(res)) return cache.put(request, res.clone()).then(() => res);
      return res;
    })
    .catch(() => null);
  if (hit) {
    event.waitUntil(refresh);
    return hit;
  }
  return (await refresh) || Response.error();
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  // Chrome devtools quirk: only-if-cached outside same-origin mode throws.
  if (request.cache === "only-if-cached" && request.mode !== "same-origin") return;
  const url = new URL(request.url);
  if (request.mode === "navigate" && request.method === "GET" && url.origin === self.location.origin) {
    event.respondWith(isShellPath(url.pathname) ? shellNavigation(event) : otherNavigation(request));
    return;
  }
  if (isNeverCache(request, url)) return;
  // React Server Component payloads depend on request headers: never cache them.
  if (request.headers.has("rsc") || url.searchParams.has("_rsc")) return;
  if (url.pathname.startsWith("/_next/static/")) {
    event.respondWith(cacheFirst(event, STATIC_CACHE));
    return;
  }
  if (isLocalAsset(url)) {
    event.respondWith(staleWhileRevalidate(event, ASSETS_CACHE));
  }
});
