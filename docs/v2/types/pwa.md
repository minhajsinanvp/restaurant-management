# PWA, error pages and frontend monitoring — MeelMate web

Contract for the installable POS, the service worker, error / offline screens, staff-facing
error copy, and the optional Sentry reporter. Owner: `meelmate-frontend`.
Related: `offline.md` (Dexie cache + outbox: the data side of offline), `api-envelope.md`.

## 1. Install (web app manifest)

`web/src/app/manifest.ts` → `GET /manifest.webmanifest` (linked from every page; Next supports
one file-based manifest, at the app root).

| Field | Value |
|---|---|
| `id` / `start_url` | `/pos` |
| `scope` | `/` (POS, KDS and the login handoffs stay inside the installed window) |
| `display` | `standalone` |
| `theme_color` / `background_color` | `#12140f` (POS `--ink`) |
| icons | `/icons/icon-{192,512}.png` (`any`), `/icons/maskable-{192,512}.png` (`maskable`, mark inside the 80 % safe circle) |
| shortcuts | Floor `/pos/floor`, Bills `/pos/bills`, Kitchen display `/kds` |

Also: `/favicon.ico` (16 + 32 + 48 px), `/icons/favicon-{16,32}.png`, `/icons/apple-touch-icon.png`
(180 px), `appleWebApp` meta in the root layout, `theme-color` meta on `/pos` and `/kds`.

Icons come from the plate-monogram logo (fork · plate with M · knife; ink `#1F1D1A`, chilli
red `#B23A2E`, cream `#F4EEE2`), whose SVG sources live in `docs/v2/design/logo/`
(`preview.html` shows every use). App icons are the mark on a full-bleed cream square
(`maskable`: mark inside the 80 % safe circle); the tab icon is the plate + M only, and the
16 px one has a pixel-drawn M (a smooth M blurs into an H at 16 px on 1x Windows screens).
Rebuild and copy:

```bash
python3 docs/v2/design/logo/make_logo.py && docs/v2/design/logo/render.sh
P=docs/v2/design/logo/png; I=web/public/icons
cp $P/favicon-16.png $P/favicon-32.png $P/apple-touch-icon.png $P/icon-192.png $P/icon-512.png \
   $P/maskable-192.png $P/maskable-512.png $I/ && cp $P/favicon.ico web/public/favicon.ico
cp docs/v2/design/logo/meelmate-{mark,mark-dark,logo-horizontal}.svg web/public/brand/
```

In-app logo (`lib/{pos,admin,kds}/brand.ts`): `/brand/meelmate-mark.svg` on light grounds
(Admin sidebar), `/brand/meelmate-mark-dark.svg` on dark ones (POS top bar, KDS, the login
story panel); the hub landing header shows `/brand/meelmate-logo-horizontal.svg`.

## 2. Service worker (`web/public/sw.js`)

Hand-written, no Workbox: about 330 lines, every rule visible in one file, no build plugin,
no extra dependency.

**Registration.** `lib/pwa/ServiceWorkerRegistrar.tsx`, mounted by `app/pos/layout.tsx` and
`app/kds/layout.tsx` only. Production builds only (`swMode()` in `lib/pwa/config.ts`).
`navigator.serviceWorker.register("/sw.js?v=<BUILD_ID>", { scope: "/", updateViaCache: "none" })`.
`BUILD_ID` comes from `next.config.ts` (`NEXT_PUBLIC_BUILD_ID`, else a build timestamp) and is
also Next's own build id and Sentry's `release`. A new build id means a new worker.

**Routing.**

| Request | Strategy | Cache |
|---|---|---|
| Navigation to `/pos`, `/pos/*`, `/kds`, `/kds/*` | network first; if a cached copy exists and the network takes > 4 s, fails, or returns 5xx, serve the cached copy; nothing cached → `/offline.html` | `mm-pages-<v>` |
| Any other same-origin navigation | network; on failure `/offline.html` (never cached) | none |
| `GET /_next/static/*` | cache first (content-hashed, immutable) | `mm-static-<v>` |
| `/brand/*`, `/icons/*`, `/_next/image?url=/brand…`, `/favicon.ico`, `/manifest.webmanifest`, `/offline.html` | stale-while-revalidate | `mm-assets-<v>` |
| **Everything else** | not touched | none |

**Never cached (hard rule, `isNeverCache`).** Any non-GET; any request with an `Authorization`
header; any cross-origin request (the API on `api.meelmate.in` / cafe subdomain); same-origin
`/api/*` and `/media/*`; React Server Component payloads (`RSC` header or `_rsc` param);
`/sw.js` itself. Menu and floor data for offline use live in Dexie (`offline.md`), not in the
worker. Only complete same-origin `200` responses that are not redirects are stored.

**Warm-up.** On install the worker fetches the static shell routes (`/pos`, `/pos/login`,
`/pos/floor`, `/pos/bills`, `/pos/day`, `/pos/account`, `/kds`, `/kds/login`, `/kds/board`,
`/kds/account`) one at a time and caches the `/_next/static` JS/CSS each one references, plus
the latin-subset fonts from those CSS files (about 1.2 MB in total). After registration
the page posts `CACHE_URLS` (resources it already loaded), and on every POS/KDS route change
`CACHE_PAGE` (so a visited ticket / receipt URL survives an offline reload). Visited dynamic
pages are capped at 60 (oldest dropped); the shell routes are never evicted.

**Not served from a template.** An unvisited dynamic URL (`/pos/ticket/<id>`) shows the offline
page: Next hydrates route params from the cached HTML, so serving another ticket's HTML would
open the wrong order.

**Update flow.** New worker installs → waits. `ServiceWorkerRegistrar` shows a bottom-left
toast "Update available. Reload to use the latest MeelMate." with **Reload** / **Later**
(44 px targets, `role="status"`). Reload → `postMessage({type:"SKIP_WAITING"})` → the worker
activates, deletes every other `mm-*` cache, claims clients → `controllerchange` → page reloads
(3 s fallback reload). First install takes over immediately (`clients.claim()`), no prompt.
The new build id is learned from freshly loaded HTML, so a screen that never navigates (a KDS
board left open all day) sees a deploy on its next full load or navigation (Next also forces a
full load when its build id changes). The `registration.update()` that runs when the tab becomes
visible only catches edits to `sw.js` itself.

**Kill switch.** Build with `NEXT_PUBLIC_DISABLE_SW=1`: the registrar unregisters every worker
on the origin instead of registering. Headers: `/sw.js` is `Cache-Control: no-cache, no-store,
must-revalidate`; CSP has `worker-src 'self'` and `manifest-src 'self'`.

**Offline page** (`public/offline.html`, self-contained). Explains that this screen isn't saved
on the device yet and that queued orders and payments are kept. Shows **Try again** and
**Back to floor** (or **Back to kitchen board** under `/kds`), and reloads by itself when the
`online` event fires, unless the user is already navigating away.

## 3. Error and not-found screens

Shared UI: `components/system/StatusPage.tsx` (+ `styles/status-page.css`, own colour tokens,
light/dark tone), `SurfaceError.tsx`, `NotFoundView.tsx`, `surfaceHome.ts`.

| File | Back link | Tone |
|---|---|---|
| `app/pos/error.tsx` | Back to floor `/pos/floor` | dark |
| `app/kds/error.tsx` | Back to kitchen board `/kds/board` | dark |
| `app/admin/error.tsx` | Back to dashboard `/admin/dashboard` | light |
| `app/superadmin/error.tsx` | Back to overview `/superadmin` | light |
| `app/error.tsx` | Go to MeelMate home `/` | light |
| `app/global-error.tsx` | by URL (root layout failed; renders its own `<html>`) | by URL |
| `app/not-found.tsx` | by URL (`surfaceFromPath`) | by URL |

Rules: never show `error.message` or a stack trace, except for `ApiError` (its message is
already written for staff and carries `(Ref: <request_id>)`). Otherwise show the Next `digest`
as "Support reference". **Try again** = `router.refresh()` + `reset()`. Offline device → "You're
offline" copy. Every boundary calls `reportError()` (no-op unless Sentry is on). Links are plain
`<a>` (full page load resets crashed client state).

## 4. Staff-facing API error copy (`lib/apiCore.ts`)

| Condition | `ApiError.code` | Message shown |
|---|---|---|
| fetch rejected, `navigator.onLine === false` | `network_error` (status 0) | You're offline. Check the Wi-Fi or mobile data, then try again. |
| fetch rejected, device online | `network_error` (status 0) | Can't reach MeelMate. Check your internet connection. |
| HTTP 403 `error.code = tenant_suspended` | `tenant_suspended` | This shop is suspended. Contact MeelMate support. |
| HTTP 403 `error.code = subscription_expired` | `subscription_expired` | Your MeelMate plan has ended — you can view data but not make changes. Contact MeelMate to renew. |
| 429 | as sent | Too many attempts. Please wait a minute and try again. |
| 401 / 403 invalid token (auth sent) | as sent | Session expired, please sign in again. |
| other 403 | as sent | You don't have permission for this action. + server reason |
| non-JSON 5xx / 4xx | `bad_response` | MeelMate had a problem… / Unexpected response… |

`(Ref: <request_id>)` is appended whenever the envelope has `meta.request_id`. Account-state
codes are **never** treated as token failures, so all four clients keep the session instead of
logging out. Helpers: `isAccountStateError(err)`, `isReadOnlyAccount(err)` (plan expired: reads
work, writes refused). No client text mentions Docker, ports or 127.0.0.1. The `next dev`
fallback API base is `http://localhost:8000/api/v1`; production without `NEXT_PUBLIC_API_BASE`
uses same-origin `/api/v1`.

## 5. Cross-tab sessions (`lib/sessionSync.ts`)

`useAdminSession`, `useOpsSession`, `usePosSession` and `useKdsSession` listen for `storage`
events on their `meelmate.<surface>.` keys (debounced 150 ms: a handoff clears and then sets
several keys).
- Signed out elsewhere → state updates and the surface guard redirects to its login.
- Signed in elsewhere / same user with a new token → state updates.
- Different user or shop → `location.reload()`, only while on that surface's path (the ops
  shell also reads the admin session and just updates).

## 6. Monitoring (Sentry, optional)

Off unless `NEXT_PUBLIC_SENTRY_DSN` is set **at build time** (Docker build arg). Optional
`NEXT_PUBLIC_SENTRY_ENVIRONMENT` (default `production`). When set, the CSP `connect-src` gains
the DSN's ingest origin, and nothing else changes.

- `lib/monitoring/index.ts`: `reportError(err, {surface, digest, tags})`, `startMonitoring()`
  (window `error` + `unhandledrejection`, installed by `MonitoringInit` in the root layout).
- `lib/monitoring/sentry.ts`: a small envelope sender (about 3 KB gzipped, a lazy chunk fetched
  only when enabled). Why not `@sentry/browser` / `@sentry/nextjs`: they add about 30 KB gzipped (more
  for the Next wrapper, plus build plugins and config rewrites) to every POS screen.
- Sends `POST <ingest>/api/<project>/envelope/?sentry_key=…` as `text/plain` (no preflight),
  `credentials: "omit"`, keepalive. Max 20 events per page load, duplicates dropped.
- **Privacy.** No `user`, no breadcrumbs, no headers or cookies. `sdk.settings.infer_ip = "never"`.
  URLs drop their query and fragment (the handoff code lives in `#mmcode=`). Messages and frames
  are scrubbed of `Token`/`Bearer` values, `authorization`/`pin`/`password`/`token`/`otp`/
  `mmcode`/approval keys, emails, Indian mobile numbers and long hex/base64 secrets. Also
  turn on **Prevent Storing of IP Addresses** and default data scrubbing in the Sentry project.
- Tags: `surface`, plus `request_id`, `error_code`, `http_status` for `ApiError`. Release =
  `BUILD_ID`.
- Ignored: offline / unreachable API, 4xx `ApiError` (validation, permission, throttle),
  `AbortError`, "Failed to fetch", ResizeObserver noise. 5xx and `bad_response` are reported.
- No source-map upload (it would need an auth token), so stack frames stay minified.

## 7. Install on an Android tablet (pilot checklist)

Not tested on real hardware yet. Requirements: HTTPS (cafe subdomain), Chrome 120+.

1. Open Chrome on the tablet and go to `https://<shop>.meelmate.in/pos/login`. Sign in once and
   open the floor, so the worker installs and warms the POS screens.
2. Chrome menu (⋮) → **Install app** (or **Add to Home screen** → **Install**). Confirm the
   name "MeelMate POS".
3. Launch from the home-screen icon. It opens full screen (no address bar) at `/pos`.
4. Kitchen tablet: long-press the MeelMate icon → drag **Kitchen display** to the home screen,
   open it and sign in to the KDS. That shortcut always opens `/kds`.
5. Offline check: open the floor, turn on Airplane mode, close the app and relaunch it. The POS
   shell must render with the Offline banner. Screens never opened on the device show the
   offline page.
6. Update check: after a deploy, reopen the app. "Update available" appears bottom-left, and
   **Reload** switches to the new version.
7. Kiosk use: Android **Settings → Security → App pinning** keeps staff in the app.
   Uninstall: long-press the icon → App info → Uninstall (this also clears its caches).

iPad / iPhone (Safari): Share → **Add to Home Screen**. The service worker works. iOS can
evict the storage of web apps that go unused (this includes the Dexie outbox), so keep the app
in daily use and flush the queue before a long break.

## 8. Verification (2026-10-17)

Production build served on `:3100`, Playwright Chromium:
- Worker active and controlling `/pos/login`; caches `mm-{static,pages,assets}-<build>`. A probe
  fetch with `Authorization`, plus `/api/` and cross-origin API probes, left nothing cached.
- Offline (`context.setOffline(true)`): reload → POS shell (floor with the Offline banner);
  `/kds/login` renders; an unvisited `/pos/ticket/<id>` → offline page.
- Rebuilt with a new build id: the toast appears, **Reload** → the new worker controls and the
  old caches are gone.
- Sentry with a local fake DSN: one envelope per error, no cookies, scrubbed message/URL, no CSP
  violation. Network-noise rejections are ignored.
- `e2e/pwa.spec.ts` (run it against a production build:
  `E2E_WEB_URL=… E2E_API_URL=… E2E_SKIP_SEED=1 npx playwright test e2e/pwa.spec.ts`).

## 9. Full screen button (POS and KDS)

`components/FullscreenButton.tsx` + `lib/ui/useFullscreen.ts`. A top-bar toggle on the POS
floor, Quick bill, ticket and the KDS board: **Full screen** → **Exit full screen**. On a phone
(≤ 480 px) the ticket's top bar has no room, so it is only on Floor / Quick bill there.

- Uses the browser Fullscreen API on the whole page (`document.documentElement`, with the
  `webkit` prefix for older Safari on iPad). It hides the browser bars and, on Android, the
  status / navigation bars, so it is useful in the installed app too.
- The label follows the real state (`fullscreenchange`): Esc, the browser's own exit, or a
  swipe on Android switch it back to **Full screen**.
- Full screen stays on while staff move between POS screens (client-side navigation keeps the
  same page). A full reload, or opening the KDS from the POS hub, leaves it; browsers only allow
  entering on a tap, never on page load.
- Hidden where the browser can't do it (iPhone Safari, a page inside an iframe). Desktop F11 is
  the browser's own full screen and is not reported to the page, so the button keeps saying
  **Full screen** then.
