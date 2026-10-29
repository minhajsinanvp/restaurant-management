# Admin speed: remembered lists, grey rows, early page code

Web only (Admin `/admin/*` and Superadmin `/superadmin/*`). No API change.

**Added 2026-10-30.** User: "instead of entire page load when clicked can we load the listing
area only and reduce the overall loading issues" (picked fixes 1 + 2 + 3).

## Why a menu click felt like a full reload

The header, sidebar and page title already stay on screen (`WorkbenchLayout`, since 2026-10-19).
What made a click feel like a reload:

1. The middle area went blank twice: first `loading.tsx` while the page's code arrived, then the
   page appeared empty (often "No … yet") while it asked the API for its list.
2. Every visit asked the API from zero, so Menu → Bills → Menu loaded Menu's lists again.
3. On the dev Mac only, `next dev` compiles a page on its first click (5–15 s). The live site
   doesn't (page code answers in 0.2–0.5 s, measured 2026-10-30).

## 1. Remembered lists (`lib/admin/rememberedGets.ts`)

- `api(path, { remember: true })` (also `apiEnvelope`), GET only, opt-in per call.
- Remembered copy present → the page gets it at once **and** the same read goes to the server
  quietly. When the fresh answer differs, `useRememberedRefresh(load)` runs the page's `load`
  again, which now gets the fresh copy from memory (no second request within
  `REMEMBER_FRESH_MS` = 3 s).
- Nothing remembered, or the copy is older than `REMEMBER_MAX_AGE_MS` (5 min) → the page waits
  for the server, as before.
- Memory only (nothing on the device; a reload starts empty). Key = surface + request headers
  (shop slug, branch, sign-in token) + path, so another shop, branch or user never sees it.
- Forgotten entirely by any write through the admin client (POST / PATCH / PUT / DELETE /
  `apiUpload`), before and after the write, and at sign-out (`clearSession`,
  `clearOpsSession`). A quiet refresh that started before a write is not stored.
- Each caller gets its own copy (stored as JSON), so a page may change what it got.
- **Never on money lists:** bills, payments, cash / shifts, day close, reports and the dashboard
  figures always wait for the server.

## 2. Grey rows (`components/admin/AdminListSkeleton.tsx`)

`<AdminListSkeleton rows={n} />` sits where a list will appear until the page's first load is
done (`loaded` flag), instead of the empty state or a bare "Loading…". Headings, filters, tabs and
buttons stay. `role="status"`, hidden "Loading…" label; no shimmer with reduced motion.

## 3. Early page code (`lib/admin/usePrefetchNavPages.ts`)

Once the sidebar is drawn, `AdminShell` calls `router.prefetch` for every sidebar link in an idle
moment (`requestIdleCallback`, else after 1.5 s). This fetches **page code only** (prerendered,
cached by Next), never API data, so the 1-CPU server does no extra API work. Covers links below
the fold and the closed phone menu, which Next's own in-view prefetch misses. `next dev` ignores
prefetch.

## Pages

Remembered + grey rows: Menu, Tables, Inventory, Suppliers, Purchase orders, Receive, Waste,
Transfer (lists only; the From branch's stock in the form stays live), Tax, Branches,
Reservations, Printer; Superadmin home, Shops, Enquiries, Printer. Grey rows only: Shifts (cash),
Attendance (reads through `lib/attendanceReport.ts`). Not yet: Staff, Audit, Shop profile,
Superadmin shop page (other open work on those files), Superadmin Biometric (reads through
`lib/opsBiometric.ts`; already shows "Loading…", no false empty state).
