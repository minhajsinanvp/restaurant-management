# MeelMate — Master Brain

_Single source of truth for "what is this product, where is it, what's missing". Updated 2026-10-13 from three specialist audits:_
- [audits/FRONTEND_2026-10-13.md](audits/FRONTEND_2026-10-13.md)
- [audits/BACKEND_2026-10-13.md](audits/BACKEND_2026-10-13.md)
- [RESEARCH.md](RESEARCH.md) (market + India compliance)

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
- **Deploy:** Docker Compose on a droplet, Caddy in front, GitLab CI to staging.
- **Details:** [ARCHITECTURE.md](ARCHITECTURE.md), [CORE.md](CORE.md), contracts in `docs/v2/types/`.

## 4. Status scorecard (updated 2026-10-14)

| Area | Built | Production-ready? |
|---|---|---|
| POS ordering / tables / takeaway / split bill / split pay | ✅ | 🟡 UX polish, tap targets, dialogs |
| KDS | ✅ | 🟡 no sound alert, polling only |
| Menu / variants / images | ✅ | 🟡 no HSN/SAC, no modifiers/add-ons |
| Inventory, recipes, suppliers, PO, receive, transfer, waste | ✅ | 🟡 role checks missing |
| Tables & reservations | ✅ | 🟡 secured (Phase 0) |
| Staff, shifts, roles | ✅ | 🟢 role matrix + manager PIN |
| Billing / invoice numbering | ✅ | 🟡 GST-compliant web receipt, gapless numbering, credit notes; thermal print agent still old layout |
| Reports (day, CSV) | ✅ | 🟢 X/Z day close, blind cash count, refunds/net sales |
| Offline POS | ✅ partial | 🔴 outbox bugs; server sync never applies; no PWA |
| Printing | ✅ | 🟡 no station routing; web uses `window.print` |
| Multi-tenant security | ✅ | 🟢 tenant enforcement + isolation suite over every route |
| Deploy / ops | ⚠️ | 🟡 prod compose + CI gates ready (not yet switched); no backups/monitoring |
| Payments gateway (UPI QR / Razorpay) | ❌ | — |
| Aggregators (Zomato/Swiggy) | ❌ | — |
| CRM / loyalty / QR ordering | ❌ | — |
| SaaS subscription billing | ❌ | — |
| Legal pages (Privacy/ToS/Refund) | ❌ | — |

**Overall:** feature coverage is strong, about **Standard-tier parity with Petpooja's core**. Security, compliance and ops hardening must happen before the first paying restaurant.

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
- [x] BE+FE: Manager PIN for void, post-bill discount, refund, reprint, NC. Reason codes. AuditLog on all money/stock/staff actions. _(NC/complimentary flow not built yet; staff role-change endpoint doesn't exist, so not audited.)_
- [x] BE+FE: Service charge off by default, removable per bill, labelled voluntary (CCPA).
- [x] FE: Receipt shows server tax only (delete the client-side 5%/2.5% fallback). Shop Profile settings page.
- [x] BE+FE: Day close. Opening float, blind cash count, variance, X-report / Z-report, business date ≠ calendar date.
- [x] FE: IST/tenant-TZ date helpers (fix the UTC "today" bug). `Intl.NumberFormat` with `currency_code` instead of a hardcoded ₹. _(2026-10-17: `lib/tenantLocale.ts` caches tz/currency from `/tenant/me/`; `todayYmd`/`addDaysYmd`; `lib/money.ts`; contract in `shop-profile.md`. Reservation `datetime-local` inputs still use the device timezone.)_
- [x] FE: Static UPI QR on the bill (`upi://pay?pa=&am=&tr=`).
- [x] Print agent: ESC/POS thermal render of the GST bill, credit notes, Z reports, ADD-ON/CANCEL KOTs (agent 0.3.0; `print-agent.md`). Roll out 0.3.0 to cafés before relying on credit-note/Z printing.
- [x] Product decisions (2026-10-14): KDS keeps tickets until lines are served regardless of bill status; discarding an open bill needs no PIN (audited) since numbers are assigned at close.
- [ ] Follow-ups: forward-only KDS bumps; admin tabs listen for `storage` events after handoff; a pending agent BILL job doesn't block a web original; offline-queued qty decrease on a fired line → 403 on sync (outbox UI); mobile app must send approval binding fields; printer page labels for credit-note/Z jobs.

### Phase 2: Reliability & ops (pilot weeks 1–4)
- [ ] FE: PWA (manifest, icons, service worker caching the POS shell + menu). Test install on an Android tablet.
- [ ] FE: Outbox hardening. ~~Recover stuck `syncing` rows~~, ~~flush lock~~, don't block the queue on one failure, ~~payments can't be dismissed silently~~. _(Stale-row replay bug fixed 2026-10-14; payments carry idempotency keys.)_
- [ ] BE: Offline sync actually applies queued transactions (idempotent by `client_uuid`).
- [ ] Ops: Automated `pg_dump` backups + tested restore. Sentry (FE+BE). Deep `/health/` (DB + Redis). Status page.
- [x] BE: CI. Tests on Postgres, `makemigrations --check`, `check --deploy`. FE: ESLint, Vitest (tax/outbox), Playwright smoke (order→bill→pay). _(2026-10-14: `docs/v2/TESTING.md`, `scripts/ci/backend_checks.sh`, GitLab `lint`/`test` stages gate MR + deploy. Needs a Docker-executor runner. E2E not yet in CI. Clear the 29 jsx-a11y warnings, then make them errors.)_
- [ ] Ops: web Dockerfile node:20 (EOL) → node:22; `npm audit` (8 issues); per-device auth tokens.
- [ ] BE: Indexes on Invoice/Payment/Order/StockMovement (tenant, status, closed_at). Pagination on lists.
- [ ] BE: Media via Caddy/S3 with upload size/type limits.
- [ ] BE: Celery worker + beat. Trial expiry, suspended-tenant block, low-stock/notification jobs.
- [ ] FE: `error.tsx` / `not-found.tsx`, friendly network errors (remove the "docker compose" text and the 127.0.0.1 fallback).
- [ ] FE: POS ergonomics. 48px targets, in-app confirm dialogs, keyboard shortcuts, phone breakpoint, KDS sound alert.
- [ ] Print: station routing (kitchen/bar), ~~KOT ADD-ON / CANCEL slips~~, cash drawer kick, Malayalam raster, notarised Mac app.

### Phase 3: Growth features (within 3 months)
- [ ] Marketing site: SEO (OG, sitemap, robots, favicon, `next/image`). **Privacy, Terms (with DPA), Refund, Contact, Pricing, About pages** (needed for Razorpay).
- [ ] Payments: Razorpay dynamic UPI QR + webhooks + settlement reconciliation. One EDC (Razorpay POS / Pine Labs).
- [ ] Aggregators: Swiggy/Zomato via UrbanPiper. Sec 9(5) "tax paid by ECO" tagging, commission tracking.
- [ ] CRM: customer phone/name on bill with DPDP consent, opt-out/erasure, WhatsApp e-bill.
- [ ] SaaS billing: tenant subscription page + Razorpay subscriptions. Read-only mode on expiry.
- [ ] Menu modifiers/add-ons. QR table menu / self-order.
- [ ] i18n (next-intl): Malayalam first, then Hindi. Malayalam raster printing.
- [ ] Code health: split the 1,731-line ticket page, unify the 4 API clients, delete legacy `pos/ kds/ admin/`.

### Phase 4: Enterprise (later)
Central kitchen, multi-branch consolidation, HR/biometric (with consent), e-invoice IRP for B2B, direct aggregator APIs, ONDC, Tally export, SOC 2 / ISO 27001, multi-currency/VAT.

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
