# MeelMate — Master Brain

_Single source of truth for "what is this product, where is it, what's missing". Updated 2026-10-13 from three specialist audits:_
- [audits/FRONTEND_2026-10-13.md](audits/FRONTEND_2026-10-13.md)
- [audits/BACKEND_2026-10-13.md](audits/BACKEND_2026-10-13.md)
- [RESEARCH.md](RESEARCH.md) (market + India compliance)
- [audits/SMALL_SHOP_2026-10-23.md](audits/SMALL_SHOP_2026-10-23.md) (owner walkthrough + Kerala small-shop market, pricing)

## 1. Product in one paragraph

**MeelMate** is a cloud restaurant management platform for Indian restaurants, cafés and chains, launching with a Kerala pilot. One login per shop covers six things:

1. A touch **POS**: tables, takeaway, split bills, split payments, discounts.
2. A **Kitchen Display (KDS)**.
3. An **owner admin**: menu, tables, reservations, inventory with recipes, suppliers, purchase orders, stock receive/transfer, waste, staff and shifts, tax, reports.
4. **Thermal printing** through a small desktop print agent.
5. **Offline billing** when the internet drops.
6. A **superadmin** console where MeelMate runs trials and plans.

It is sold in three tiers (Basic / Standard / Enterprise). Each tier switches modules on through `PlanFeature`, with no code forks. Phase 2 adds a React Native POS app (`meelmate-app/`).

## 2. Who uses it

| Persona | Surface | Core jobs |
|---|---|---|
| Cashier / captain / waiter | `/pos` (tablet, phone, desktop) | Take order → send KOT → bill → collect cash/UPI/card → print |
| Kitchen | `/kds` | See tickets → preparing → ready → served |
| Owner / manager | `/admin` | Menu, prices, stock, staff, tax, reports, branches |
| MeelMate ops | `/superadmin` | Enquiries → trial shop → plan/modules → demo data |
| Prospect | `/` (meelmate.in) | Learn and enquire |

## 3. Architecture (short)

- **Backend:** Django 5.2 + DRF modular monolith, `/api/v1/`, Postgres 18, Redis 8.
  - Multi-tenant shared schema (`tenant` FK).
  - Tenant resolved from the subdomain `{slug}.meelmate.in` or the `X-Tenant-Slug` header.
  - JSON logs with `X-Request-ID`.
- **Frontend:** one Next.js 15 / React 19 app in `web/`, plus a Dexie offline outbox.
- **Print agent:** `print-agent/` polls print jobs and sends ESC/POS over USB, Bluetooth or LAN.
- **Deploy:** Docker Compose on a droplet, Caddy in front; merge to `staging` → GitLab job on our droplet runner (no shared minutes) deploys with checks + auto-rollback.
- **Details:** [ARCHITECTURE.md](ARCHITECTURE.md), [CORE.md](CORE.md), contracts in `docs/v2/types/`.

## 4. Status scorecard (updated 2026-10-17)

| Area | Built | Production-ready? |
|---|---|---|
| POS ordering / tables / takeaway / split bill / split pay | ✅ | 🟢 48px targets, in-app dialogs, shortcuts, phone layout; 🟡 no table shift/merge |
| KDS | ✅ | 🟢 chime + mute, forward-only bumps, visibility-aware polling |
| Menu / variants / images | ✅ | 🟡 no HSN/SAC, no modifiers/add-ons |
| Inventory, recipes, suppliers, PO, receive, transfer, waste | ✅ | 🟡 role checks missing |
| Tables & reservations | ✅ | 🟡 secured (Phase 0) |
| Staff, shifts, roles | ✅ | 🟢 role matrix + manager PIN |
| Biometric attendance (eSSL / ZKTeco push) | ✅ | 🟡 built 2026-10-24; Superadmin → Biometric, attendance table + CSV, work hours, staff consent 2026-10-27; pilot X2008 live at bigdaycafe 2026-10-27; one driver |
| Billing / invoice numbering | ✅ | 🟡 GST-compliant web receipt, gapless numbering, credit notes; thermal print agent still old layout |
| Reports (day, CSV) | ✅ | 🟢 X/Z day close, blind cash count, refunds/net sales |
| Offline POS | ✅ | 🟢 replay-safe (`Idempotency-Key`), non-blocking outbox, PWA shell; 🟡 not yet field-proven |
| Printing | ✅ | 🟢 station routing + cash drawer (agent 0.4.0); Mac menu-bar app with Bluetooth + live printer status in POS/Admin (0.6.0); bills-only switch, superadmin printer view + copies per kind (0.7.0); superadmin printer map (shop admin read-only); several printers per computer, any mix of USB / Bluetooth / LAN, Printers window + menu per printer, "Prints" read-only from Superadmin, Mac printer (CUPS) — Mac app 1.0.0; 🟡 Windows build untested on hardware, no Malayalam |
| Multi-tenant security | ✅ | 🟢 tenant enforcement + isolation suite over every route |
| Deploy / ops | ✅ | 🟡 deploy switched to prod compose, backups + restore drill, health/ready, Sentry-ready; needs droplet switch, Spaces, DSNs, uptime monitor |
| Payments gateway (UPI QR / Razorpay) | ❌ | — |
| Aggregators (Zomato/Swiggy) | ❌ | — |
| CRM / loyalty / QR ordering | ❌ | — |
| SaaS subscription billing | ❌ | 🟡 read-only mode on expiry exists (`tenant-lifecycle.md`); yearly plan dates + "Paid +1 year" + due reminders in Superadmin (2026-10-31, ops-admin.md § Yearly plan), money is collected by hand |
| Legal pages (Privacy/ToS/Refund) | ❌ | — |

**Overall:** about **parity with Petpooja's ₹12k Base plan** on dine-in billing, KOT/KDS, inventory and day close, and ahead on GST correctness, audit and offline. Phases 0–2 are done. What blocks a client handover is now product scope, not hardening: see Phase 3 and [audits/COMPETITIVE_2026-10-17.md](audits/COMPETITIVE_2026-10-17.md).

## 5. Production gap list (work queue)

Tick items here when closed and log them in `LEARNING_LOG.md`. Owner: **FE** = `meelmate-frontend`, **BE** = `meelmate-backend`.

### Phase 0: Security blockers (do first; nothing ships before these)
- [x] BE: One shared tenant-auth permission. Requires login, requires `user.tenant_id == request.tenant.id`, rejects the print agent. Remove `AllowAny` everywhere except an explicit public allowlist (enquiry, login, shop resolve).
- [x] BE: Cross-tenant test suite (every endpoint, token A + slug B → 403/404).
- [x] BE: Restrict the print-agent principal to print-job endpoints only.
- [x] BE: Role matrix. Price, discount, stock adjust, void, staff and tax changes are owner/manager only. _(Done 2026-10-13 in `apps/core/roles.py`: menu price/stock/staff/tax/tables config = owner/manager. Bill discount (`pricing`) and line void stay with billing/floor roles per the baseline; kitchen/staff never. Manager PIN for void/discount is Phase 1.)_
- [x] BE: Throttling on login, ops_login and enquiry. Expiring per-device tokens. _(Done 2026-10-13: throttles + 30-day TTL. Tokens are still one per user, shared across devices; per-device tokens are a follow-up.)_
- [x] BE: Env-driven settings. `DEBUG=False`, real `SECRET_KEY`, HSTS, SSL redirect, secure cookies, `SECURE_PROXY_SSL_HEADER`. `check --deploy` clean.
- [x] BE/Ops: Production compose (`docker-compose.prod.yml`; deploy scripts not yet switched).
  - No `--reload` or bind mount; gunicorn with N workers.
  - Dependencies baked into the image.
  - DB/Redis ports not published; strong credentials; Redis auth.
  - `migrate` must fail the deploy.
- [x] FE: Security headers (CSP, HSTS, frame-ancestors, Referrer-Policy).
- [x] FE+BE: Replace the `#mmhandoff` token-in-URL with a one-time server code. _(2026-10-14: `#mmcode=` single-use 60 s code, bound to the requesting browser via `mm_handoff_bind` cookie; `auth.md`.)_
- [x] FE: Scope the outbox per user and clear it on logout. Wrap `JSON.parse` of the session in try/catch. _(Done 2026-10-13: scoped per user+tenant; logout keeps jobs and warns instead of clearing, to avoid losing payments.)_

### Phase 1: Legal bill & money integrity (before the first paying restaurant)
- [x] BE: Shop/Branch legal profile. Legal name, address, state code, GSTIN, FSSAI no., tax regime (regular 5% / specified-premises 18% / composition).
- [x] BE: HSN/SAC on items (default 996331). Place of supply + IGST path. Per-rate tax breakdown. Round-off line. B2B buyer name/GSTIN.
- [x] BE: Composition mode prints a **Bill of Supply** with the required legend.
- [x] BE: Gapless invoice counter per (GSTIN/branch, FY, series). Lock the invoice row on pay/close. Payment idempotency key. _(Number assigned at close; open bills `OPEN-…`; `invoice-numbering.md`.)_
- [x] BE+FE: Credit notes / refunds against closed invoices. Closed invoices immutable. Reprints marked "DUPLICATE".
- [x] BE+FE: Manager PIN for void, post-bill discount, refund, reprint, NC. Reason codes. AuditLog on all money/stock/staff actions (plain sentences + Superadmin → Activity across shops, also with Audit log off, 2026-10-30, `audit.md`). Shop switch: PIN on/off _(2026-10-25; superadmin only, one switch since 2026-10-30, `manager-approval.md` § Shop setting)_; PIN for discarding a printed bill and lowering its service charge on the ticket _(2026-10-25)_. _(NC/complimentary flow not built yet; staff role-change endpoint doesn't exist, so not audited.)_
- [x] BE+FE: Service charge off by default, removable per bill, labelled voluntary (CCPA).
- [x] FE: Receipt shows server tax only (delete the client-side 5%/2.5% fallback). Shop Profile settings page.
- [x] BE+FE: Day close. Opening float, blind cash count, variance, X-report / Z-report, business date ≠ calendar date.
- [x] FE: IST/tenant-TZ date helpers (fix the UTC "today" bug). `Intl.NumberFormat` with `currency_code` instead of a hardcoded ₹. _(2026-10-17: `lib/tenantLocale.ts` caches tz/currency from `/tenant/me/`; `todayYmd`/`addDaysYmd`; `lib/money.ts`; contract in `shop-profile.md`. Reservation `datetime-local` inputs still use the device timezone.)_
- [x] FE: Static UPI QR on the bill (`upi://pay?pa=&am=&tr=`).
- [x] Print agent: ESC/POS thermal render of the GST bill, credit notes, Z reports, ADD-ON/CANCEL KOTs (agent 0.3.0; `print-agent.md`). Roll out 0.3.0 to cafés before relying on credit-note/Z printing.
- [x] Product decisions (2026-10-14): KDS keeps tickets until lines are served regardless of bill status; discarding an open bill needs no PIN (audited) since numbers are assigned at close. _(Changed 2026-10-25: a **printed** bill needs the PIN — the guest has it — switchable per shop, `manager-approval.md`.)_
- [x] Follow-ups (2026-10-17): ~~forward-only KDS bumps~~; ~~admin tabs listen for `storage` events after handoff~~; ~~a pending agent BILL job doesn't block a web original~~; ~~offline-queued qty decrease on a fired line~~ (blocked offline + clear sync error); ~~printer page labels for credit-note/Z jobs~~. **Still open:** mobile app (`meelmate-app`) must send approval binding fields, `Idempotency-Key` and `X-Offline-Replay` on replays.

### Phase 2: Reliability & ops (pilot weeks 1–4)
- [x] FE: PWA (manifest, icons, service worker caching the POS shell). _(2026-10-17, `pwa.md`; verified offline reload on a production build. **Real Android tablet install still to test.**)_
- [x] FE: Outbox hardening: one failure only holds jobs on the same order/invoice/table; retry vs staff-action classes with backoff. _(2026-10-17, `offline.md`.)_
- [x] BE: Offline sync applies safely: every POS mutation is idempotent by `Idempotency-Key` (= outbox `client_uuid`) on the real endpoints. _(2026-10-17; `/sync/transactions/` stays a ledger for the RN app.)_
- [x] Ops: Automated `pg_dump` backups + tested restore (`scripts/ops/`, weekly drill). Sentry (FE+BE, env-gated). `/health/ready/` (DB + Redis + migrations). Status page = external uptime monitor on `/health/ready/` (`docs/v2/OPS.md`). _(Needs Spaces bucket, DSNs and a monitor account.)_
- [x] BE: CI. Tests on Postgres, `makemigrations --check`, `check --deploy`. FE: ESLint, Vitest (tax/outbox), Playwright smoke (order→bill→pay). _(2026-10-14: `docs/v2/TESTING.md`, `scripts/ci/backend_checks.sh`, GitLab `lint`/`test` stages gate MR + deploy. Needs a Docker-executor runner. E2E not yet in CI. 2026-10-17: jsx-a11y warnings cleared and promoted to errors. 2026-10-25: GitLab shared-runner minutes ran out and blocked deploys, so CI is now deploy-only on our droplet runner; the gates run on the dev machine before every push, and the deploy itself checks settings / missing migrations / the migration plan and rolls back a failed start — `docs/v2/deploy/CI_CD.md`.)_
- [x] Ops: web Dockerfile node:22 (non-root); `npm audit` non-breaking fixes (remaining: postcss inside Next → Next 16; lint-only tooling); per-device auth tokens (`core.AuthToken`, `auth.md`).
- [x] BE: Indexes on Invoice/Payment/Order/OrderLine/StockMovement (built concurrently). Opt-in pagination + caps (`api-envelope.md`).
- [x] BE: Media via Caddy (`deploy/Caddyfile.example`, Django stops serving media in prod) with upload size/type limits (Pillow-verified). _(S3 media later.)_ Staging droplet got the `(media)` block on 2026-10-18 (photos had 404'd since the 10-17 deploy; LEARNING_LOG).
- [x] BE: Celery worker + beat. Trial expiry, suspended/expired tenant enforcement (`tenant-lifecycle.md`), low-stock digest, token/idempotency purge.
- [x] FE: `error.tsx` / `not-found.tsx` per surface, friendly network and account-state errors.
- [x] FE: POS ergonomics. 48px targets, in-app confirm dialogs, keyboard shortcuts, phone breakpoint, KDS sound alert.
- [x] Print: station routing (kitchen/bar), ~~KOT ADD-ON / CANCEL slips~~, cash drawer kick (auto + PIN no-sale). _(Moved to Phase 3: Malayalam raster, notarised Mac app, CANCEL slip for partial qty void, one agent → several printers.)_
- [ ] **Call audit 2026-12-03** (`docs/v2/design/call-audit.html`: 58,129 calls/day for ~121 sales actions, 65% print app polls). Round 1 server-only: ~~deploy A — DB connections kept 60 s, menu list fixed queries, stale-job sweep ≤ every 2 s on hot reads, printer setup ticks cached~~ _(2026-12-03, `apps/core/tests/test_call_costs.py`)_; ~~deploy B — lighter heartbeat, print app empty poll answered before tenant / token lookups~~ _(2026-12-12, built, not deployed: `apps/printjobs/tests/test_call_audit_b.py`, `print-jobs.md` § Idle answer / § Lighter heartbeat)_. Round 2 web (one live call, 304 + per-shop change number, idle slowdown, back-off), round 3 print app (5 s idle poll, one loop per PC, 60 s heartbeat), round 4 phone app.
- [ ] Ops follow-ups: one-time droplet switch (`OPS.md` §2), re-run the broken-migration deploy drill, Spaces + Sentry DSNs + uptime monitor, Playwright e2e in CI, non-root API container.
- [x] Droplet load on 1 CPU / 1 GB (no budget to resize, 2026-10-31): print polls answered from Redis when the shop has nothing pending (`print-jobs.md` § Poll shortcut), health checks without Python / Node / Django starts, beat inside the worker (`OPS.md` §1). _Still open (user, root): delete Step Up / Gandhi quiz / snapcall from the droplet, Docker live-restore + restart, then watch dockerd memory per deploy._

### Phase 3: Client handover + growth (order from [audits/COMPETITIVE_2026-10-17.md](audits/COMPETITIVE_2026-10-17.md))
Start the slow external steps now: entity/D-U-N-S, UrbanPiper partner email, Meta business verification, lawyer review of legal pages.
- [ ] 1. **Run the floor** (handover blocker): ~~menu modifier/add-on groups (priced, on KOT)~~ _(2026-10-17, `modifiers.md`; recipe deduction per option still open)_ + ~~preset kitchen notes~~ _(2026-10-17, `kitchen-notes.md`)_; ~~table shift/merge/move lines~~ _(2026-10-17, `table-moves.md`)_; ~~NC/complimentary + item discount with reason + PIN~~ _(2026-10-17, `line-discounts.md`)_; ~~packing charge~~ _(2026-10-17, `packing-charge.md`)_; ~~takeaway tokens~~ _(2026-10-17, `takeaway-tokens.md`)_; ~~item "Not available" switch + bulk on/off~~ _(2026-10-19, `item-availability.md`)_. Still open: recipe deduction per modifier option; split the ticket page (now ~1,950 lines).
- [ ] 2. **Print anywhere** (handover blocker): ~~Mac app installer + Bluetooth + printer online/offline + KOT print status in POS~~ _(2026-10-17, agent 0.6.0, `print-agent.md` § Mac app)_; several printers per computer, any connection, Superadmin sets what each prints (Mac first, `print-agent/windows/PLAN.md` "Order of work": ~~drop 1 engine~~ _(2026-10-25, agent 0.10.0, `print-agent.md` § Several printers)_, ~~drop 2 Printers window~~ _(2026-10-25, agent 0.11.0, `print-agent.md` § Printers window)_, ~~drop 3 Mac printer + DMG 1.0.0~~ _(2026-10-25, installed on the user's Mac, real Food Chow test page)_, ~~drop 4 Superadmin printer cards + Bill printing on Admin → Printer~~ _(2026-10-25)_); Windows app 1.1.0 written (tray + Printers window + Windows printer / USB / Bluetooth, installer built by GitHub Actions, `print-agent.md` § Windows app) — still to test on the Windows PC with real printers; LAN-first setup, certified hardware kit; CANCEL slip for partial qty void.
- [ ] 3. **Month-end for the accountant** (legal): sales + credit-note registers, GST by rate, HSN B2B/B2C (Table 12), documents issued (Table 13), GSTR-1 CSVs; then Tally XML export.
- [ ] 4. _(Not needed for the pilot: no Swiggy/Zomato, 2026-10-17.)_ **Channels** (legal if the client uses aggregators): order channels, per-channel prices, Sec 9(5) ECO orders off the tax-invoice series, commission/payout, Table 14(b). Model on UrbanPiper data.
- [ ] 5. **Launch kit:** Privacy, Terms (with DPA), Refund, Contact, Pricing, About; SEO basics; bulk menu/stock import + receipt logo; owner 2FA; support runbook.
- [ ] 6. **Customer & e-bill:** DPDP consent capture, signed receipt link, `wa.me` share, phone/delivery orders; automatic WhatsApp once Meta/BSP is ready.
- [ ] 7. **Money in:** opt-in Razorpay dynamic UPI QR + webhooks + settlement; MeelMate subscriptions (read-only mode already exists).
- [ ] 9. **Production vs Sales** (`production-vs-sales.md`): ~~step 0 old recipe removed + slice 1 setup (Production recipes, usable %, sizes, other cost)~~ _(2026-12-12, branch `production-vs-sales`, not deployed)_; next: slice 2 Give to kitchen + close, slice 3 report by stock item, slice 4 pots.
- [ ] 8. **Grow:** UrbanPiper live, Malayalam POS/KDS + raster KOTs, ~~reports v3 (vs previous period, sales by hour, best / slow items)~~ _(2026-10-25)_ + owner daily summary, ~~food cost per item~~ _(2026-10-25, `reporting.md` § Item profit; size share on variants)_ / P&L, view-only QR menu (FSSAI fields). _(2026-10-18: shop public page with a view-only menu at `{slug}.meelmate.in/`, off per shop, `shop-page.md`; first client Nut.Mug via `seed_shop_pack nutmug`. Still open: QR print, menu photos while media 404s.)_
- [ ] **Printer control** (asked 2026-10-18, built in this order): ~~bills-only switch (KOT / bill print checkboxes in Admin → Printer)~~ _(2026-10-18, `print-jobs.md` § Tenant prefs)_; ~~Printers module switches on when a shop's print app connects~~ _(2026-10-18, `plan-modules.md` § Auto-on)_; ~~remove an old printer~~ _(2026-10-18, `print-jobs.md` § API)_; ~~superadmin sees each shop's printers~~ _(2026-10-18, `print-jobs.md` § Ops)_; ~~copies per print type set by superadmin~~ _(2026-10-18, `print-jobs.md` § Copies; bill copies ORIGINAL FOR RECIPIENT / DUPLICATE FOR SUPPLIER)_; ~~superadmin printer map: tick what each printer prints (Bills / Cash drawer / KOT / KOT sections), Admin → Printer read-only + retry~~ _(2026-10-18, `print-jobs.md` § Printer map)_; ~~bill looks per shop (Classic / Khamang style, superadmin), heading BILL on every bill, double-size total, about 1.3 cm before every cut (agent 1.2.1), Scan to pay QR and MeelMate line as superadmin switches~~ _(2026-10-29, `receipt.md` § Bill looks, agent 1.2.0)_; ~~bill rows: size short names `(H)` `(Q)` `(F)` (owner's Short name box in Admin → Menu, blank = first letter), Item / Qty / Rate / Amount heading on every bill (58 mm: no Rate), qty on the item's row, BILL AMOUNT label, waiter name as a superadmin switch~~ _(2026-10-30, `receipt.md` § Bill looks, agent 1.2.3)_; ~~Rate on 58 mm bills too, an Item · Qty · Rate · Amount heading on the table bill panel, Counter rows a grey @ rate line~~ _(2026-10-31, `receipt.md` § Bill looks, `quick-bill.md` § Bill panel columns, agent 1.2.5)_; ~~cook times (cooking switch, minutes, sheet) superadmin only~~ _(2026-10-29, `service-speed.md` § Superadmin cook times)_; ~~printer offline: Counter stamp follows the real slip (PRINTING… / PRINTED / amber NOT PRINTED + Reprint), slip timeout 5 s, print app 1.2.4 fails a job at once while the printer is offline and re-checks every 2 s~~ _(2026-10-30, `quick-bill.md` § Pre-bill slip, `print-agent.md` § Offline printer)_; ~~same stamp on the ticket (no pop-up), NOT PRINTED reason in the printer pill's words~~ _(2026-10-30, `quick-bill.md` § Pre-bill slip, `print-jobs.md` § Timeout)_; ~~supplier (pass) printer: a copy of every KOT with all items on one slip, several per branch~~ _(2026-11-02 slice 1, `print-jobs.md` § Supplier printer)_; ~~each supplier printer takes all tables or picked tables + Takeaway & counter~~ _(2026-11-02 slice 2)_; ~~shop choices: add-ons new items only / full order again, cancels small slip / full order with the item crossed~~ _(2026-11-02 slice 3)_; ~~single menu items in KOT sections (item wins over its category)~~ _(2026-11-02 slice 4)_; Mac Bluetooth: shorter connect wait + check on its own thread (needs a printer to test). Mac DMG 0.7.0 built 2026-10-18 (`print-agent/macos/dist/`). **Still open:** install it on café Macs, Windows agent 0.7.0 build, before setting copies above 1.
- [ ] **Asked 2026-10-19:** ~~GST off for a shop: "Not GST registered" tax type, no GSTIN allowed, bills print as BILL~~ _(2026-10-19, `shop-profile.md` § Regimes)_; ~~hide "Setup" in the Admin sidebar once setup is done~~ _(2026-10-19, `onboarding.md` § UI)_; ~~waiter-wise orders, sales and money collected~~ _(2026-10-19, `staff-sales.md`)_; ~~Small shop = Dashboard · Tables · Menu · Staff · Reports · Printer (+ kitchen screen), other admin pages switchable per shop in superadmin~~ _(2026-10-19, `plan-modules.md` § Admin page modules)_. Still open: reassign an order to another waiter, waiter name on the printed bill/KOT, server-side gating of the page modules.
- [ ] **Module switches do real work** (pilot runs as a counter shop): ~~kitchen screen ≠ KOT, tables need billing only~~; ~~`counter` preset (billing + printers)~~; ~~Stock off ignores recipes server-side~~ _(2026-10-17, `plan-modules.md`)_; ~~server-side endpoint gating for every module (incl. no print jobs while Printers is off, Tax off = Bill of supply)~~ _(2026-10-29 slice 3, `plan-modules.md` § Server gating map)_; ~~POS opens to takeaway when Tables is off~~ _(2026-10-24: opens on Quick bill, `quick-bill.md` § Opening)_; ~~superadmin warns before a switch-off~~ _(2026-10-29: impact popup + save summary on Superadmin → shop → Modules, stop-first blockers from the preview API, `plan-modules.md`)_; ~~shop-side web follows every switch (one cached features hook, POS layout gate, a 403 shows "Not available")~~ _(2026-10-29 slice 4, `plan-modules.md` § UI gating (web))_.
- [ ] **Asked 2026-10-24 — Quick bill (counter mode):** ~~tap = +1, Cash / UPI bill-pay-print in one call, cash given → change, Parcel chip, Open as ticket~~; ~~bill first, pay later: Print bill → Unpaid bills → settle~~ _(2026-10-24, `quick-bill.md`)_. ~~receipt-preview panel with Print / Cash / UPI as equal tiles, settle the printed bill from the panel, shop setting for no second print after a pre-bill, Eat here / Takeaway (F2), add items to a printed bill, square tiles on full width~~ _(2026-10-24)_. ~~compact bill: only the legal lines (40 → 19 printed lines), then table and ticket bills too (`Table: T4` row)~~ _(2026-10-24, `receipt.md` § Compact bill; agent 0.9.0)_. ~~item short codes, top sellers first~~ _(2026-10-25, `quick-bill.md` § Short codes and top sellers)_. ~~superadmin switch to hide ★ Top sellers per shop (POS screen tab)~~ _(2026-10-30, same §)_. ~~remove items from a printed bill (manager PIN, CANCEL KOT)~~ _(2026-10-25, `quick-bill.md` § Remove items from a printed bill)_. ~~bill discount (manager PIN at Apply) + split pay (cash part, rest on UPI / card) on the quick screen; Open as ticket moves into More~~ _(2026-10-25, `quick-bill.md` § Discount and split pay; design `docs/v2/design/quick-bill-discount-split.html`)_. ~~one Edit items screen (add + take off + whole item, PIN typed on the screen)~~ _(2026-10-30, `quick-bill.md` § Edit items on a printed bill)_. ~~next bill straight from a paid Counter / Takeaway ticket (menu tap → Quick bill with that item, New bill · Esc)~~ _(2026-10-30, `quick-bill.md` § Table bill panel)_. ~~tap the printed bill to edit, no band above it, Edit items on the table / token ticket too (menu tap adds to the same bill)~~ _(2026-10-30, `quick-bill.md` § Edit items on a printed bill)_. ~~a bill picked from Unpaid bills opens on the bill panel with its items (no pay sheet), a half-made new bill is parked and comes back after~~ _(2026-10-30, `quick-bill.md` § Unpaid bills)_. ~~parcel customer name + phone on takeaways (optional; under TOKEN on bill + KOT; Unpaid bills / Open orders with call link + search)~~ _(2026-11-15, `takeaway-tokens.md` § Parcel contact; print app 1.2.9)_. Still open: item discount on the quick screen (next design), business bill (buyer GSTIN, name, address required), ~~Open tickets button only when the count > 0 (option A, drop-down like Unpaid) + name menu (Clock in/out, Admin, Account, Sign out)~~ _(2026-10-25, `quick-bill.md` § Open tickets and the name menu)_, ~~Open orders screen: every open order with items + total, Cash / UPI / Card / Print bill on each card, all shops (replaces the Open tickets drop-down)~~ _(2026-10-25, `quick-bill.md` § Open orders screen)_, then Open as ticket for owner / manager only; small-shop audit §2.1: Malayalam names, pre-bill reprint to the print agent from Unpaid bills.
- [x] **Asked 2026-10-24 — superadmin suspend/delete:** suspend is audited (`tenant.status.update`); safe delete for a suspended shop that never issued a bill, shop code typed to confirm _(2026-10-24, `ops-admin.md` § Delete a shop)_.
- [ ] **Asked 2026-10-24 — biometric attendance (client's eSSL X2008), MeelMate's own global / device settings, not csap-erp's eSSL-only setup:** ~~vendor-neutral core + `zk_adms` driver, global profile / shop rules / device overrides, toggle punch rule, Admin → Attendance devices~~ _(2026-10-24, `biometric.md`)_. ~~backend for superadmin devices / profiles API, attendance report + daily / summary CSV, staff consent (DPDP), `biometric_simulate`~~ _(2026-10-27, `biometric.md` § Ops / § Staff consent, `staff-shifts.md` § Attendance report; Superadmin → Biometric + consent tick + Staff shifts → Attendance report)_. ~~install `deploy/iclock.caddy` on the droplet and point the device at it~~ _(2026-10-27, X2008 live at bigdaycafe)_. ~~daily attendance table as the main Attendance view (working / break / total, every punch, present / absent / half day, late / early)~~ _(2026-10-27, `staff-shifts.md` § Attendance day view, `biometric.md` § Work hours)_. **Asked 2026-10-31:** ~~server: superadmin switch "attendance in staff app", my attendance (today + 7 days), staff add / remove requests approved by owner / manager, admin add / change / remove (hidden, kept) / put back~~ _(2026-10-31, `staff-shifts.md` § Staff app attendance, requests and admin fixes)_; ~~Admin Requests tab + Add / Edit / Remove / Put back on the Day view, Superadmin switch line~~ _(2026-10-31, web)_; ~~phone app Account card + Ask to fix + My requests, Floor Clock in pill removed~~ _(2026-10-31, meelmate-app branch `staff-attendance`)_. Release order: deploy the server before handing out the app (an older server just hides the card). Still open: leave / week off / holidays, payroll on top of the same numbers, `zk_lan` + CSV import drivers.
- [x] **Asked 2026-10-31 — Promote an item** (sell it today, less waste): manager switches a dish to Promoted (Admin → Menu, POS / app hold sheet), waiters see a PROMOTED badge + Promoted chip on web POS and the phone app, it ends by itself at 05:00, Reports counts promoted plates per waiter _(2026-10-31, `promote-item.md`)_
- [ ] **Asked 2026-10-31 — Waiter rings** (the order taker's phone reminds them): ~~"food served?" after the last send, "ask for more or close the bill" after Served, "check the parcel" on takeaway, each on / off + minutes in Superadmin → shop → Waiter rings; Served / Given + snooze +5 / +10 / +15 on the ring and the ticket; rings while the app is open~~ _(2026-10-31, `waiter-rings.md`; app branch `waiter-rings`)_. Still open: rings on a locked phone (the phone's own alarm, no server push), a ring sound, Served on the web POS.
- [ ] **Asked 2026-11-15 — Malayalam version (new module, later):** one per-shop On / Off switch (plan module, superadmin) that shows Malayalam everywhere it is ready (expense types, item names, POS / KDS labels, raster KOTs). Off by default; not needed now. First step 2026-11-15: Malayalam taken off the Expenses screens (chips, list, add-type box, report bars, browser voucher, page titles); `name_ml` / `type_name_ml` data and the seeded Malayalam names stay in the database so the switch can bring them back.
- [ ] **Asked 2026-11-15 (Mazak) — Expenses book** (expense + salary vouchers, purchase list): ~~backend: module `expenses.book`, shop's own types with Malayalam names, cash / UPI, paid to, voucher numbers, cancel with reason, cash expenses lower Day close expected cash, report (by type / paid to, Sales − Expenses = Left, CSV), owner-only monthly salary sheet, superadmin voucher print switch with browser fallback~~ _(2026-11-15, `expenses.md`, branch `expenses-book`)_. ~~web screens: Admin › Expenses (Book / Report / Salary sheet), POS › Expenses (name menu + Day), browser voucher print, Day close Expenses (cash) line + rows, Reports card, Superadmin voucher switch~~ _(2026-11-15, `expenses.md` § Web, branch `expenses-book`)_. Still open: print app 1.2.8 `expense_voucher` renderer.
- [ ] **Asked 2026-11-15 — owner tabs in the phone app** (one app for all roles): ~~Today · Bills · Menu · More for owner / manager, saved-shop switcher, tabs follow module switches~~ _(2026-11-15, `owner-app.md`, meelmate-app `feature/owner-tabs`, app 1.8.1 on the demo phone)_; ~~7-day bars on Today (day report `by_day`, business days)~~ _(2026-11-15, `reporting.md`)_. ~~Reports tab, Quick bill, printer pill, Billing opens Tables or Quick bill~~ _(2026-12-03, `owner-app.md`, app 939a5c7, day report `by_item`)_. Still open: Staff / attendance approvals, day close, stock, one owner login across shops (server account model).
- [ ] Code health: unify the 4 API clients, delete legacy `pos/ kds/ admin/`, notarised Mac agent (Apple developer account).

### Phase 4: Enterprise (later)
Central kitchen, multi-branch consolidation, HR/payroll (biometric punches started 2026-10-24), e-invoice IRP for B2B, direct aggregator APIs, ONDC, Tally export, SOC 2 / ISO 27001, multi-currency/VAT.

## 6. Key decisions & rules
- [DECISION] Modular monolith; tier gating only via `PlanFeature`.
- [DECISION] Postgres only; config via `local_settings.py` (move secrets to env for prod — Phase 0).
- [DECISION] Closed invoices are immutable → credit notes.
- [DECISION] India-first but `currency_code` + `TaxProfile` abstraction for global.
- [DECISION] Aggregators via middleware (UrbanPiper) first, direct APIs later.
- [DECISION] Service charge off by default (CCPA 2022 + Delhi HC 2025).

## 7. How to work on this repo
- Specialist agents: `.claude/agents/meelmate-frontend.md`, `meelmate-backend.md`, `meelmate-research.md`.
- Flow: explain → update `docs/v2/types/` → smallest slice → tests → `LEARNING_LOG.md` entry → tick §5.
- Local: see `README.md` / `DOCKER.md`. Demo: `manage.py bootstrap_pos_demo` (democafe).
