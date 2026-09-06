# Restaurant Management SaaS — Architecture & Build Roadmap

**Goal:** Turn your Django + Next.js foundation into a product that scales from "simple shop billing" to "full enterprise ERP" (biometric HR, waste management, multi-branch) without a rewrite at each tier. India-first, global-ready.

---

## 0. Decide the tiers before writing module code

Everything downstream (schema, permissions, pricing) depends on this. Lock it now:

| Tier | Who | Modules included |
|---|---|---|
| **Basic** | Small shop / stall | Billing (POS), simple inventory |
| **Standard** | Mid-size restaurant | + Orders/KDS, tables, staff shifts, reporting |
| **Enterprise** | Multi-branch / chain | + Biometric HR/payroll, waste management, multi-branch consolidation, API integrations |

Every module you build should be **gateable by tier**, not hardcoded into "the app." This is the single biggest architectural decision — it turns feature scoping into a config change instead of a code fork.

---

## 1. Core architectural decisions (lock these before Sprint 1)

### 1.1 Modular monolith, not microservices — yet
With a small team and tight timeline, microservices will slow you down (network calls, deployment overhead, distributed debugging). Build a **modular monolith**: one Django project, but apps are strictly separated with clean boundaries (no cross-app model imports — see §7). This gets you 90% of microservices' maintainability with 10% of the operational cost. You can peel off a module (e.g., biometric ingestion, or reporting) into its own service later *only if* a specific tenant's load demands it.

### 1.2 Multi-tenancy strategy
You'll have many small tenants (shops) and eventually a few large ones (chains). Recommendation:
- **Shared database, shared schema, `tenant_id` on every tenant-scoped model.** Cheapest to run, easiest to migrate, easiest to run cross-tenant analytics for your own SaaS metrics.
- A `TenantAwareModel` abstract base + a manager that auto-scopes querysets by `request.tenant` (set via middleware, resolved from subdomain or custom domain mapping).
- Don't build schema-per-tenant (django-tenants) preemptively — it adds real operational weight (migrations run N times, connection pooling gets harder). Only reach for it if a specific enterprise client demands data isolation for compliance reasons.

### 1.3 API-first contract
Django REST Framework backend, Next.js as one consumer among possibly several (POS terminal PWA, future kiosk, future mobile app). Keep the API versioned (`/api/v1/`) from day one — you *will* need to break contracts as the product grows tiers.

### 1.4 Feature-flag / plan-gating layer
A `PlanFeature` model (tenant → plan → enabled features) checked via a decorator/permission class, not scattered `if tenant.plan == 'enterprise'` checks. This is what lets you sell Basic today and flip a tenant to Enterprise later with zero code deploy.

### 1.5 i18n & region abstraction (India now, global later)
Cheap to do now, expensive to retrofit:
- Every money field: `Decimal` + explicit `currency_code` (don't hardcode ₹).
- `TaxProfile` as a pluggable rule (GST slabs for India now; VAT/sales-tax profiles later — same interface, different implementation).
- Store all timestamps in UTC, render in tenant's configured timezone.
- Use Django's translation framework from day 1 even if only English is live — wrapping strings later across a full codebase is a miserable, error-prone job.

### 1.6 Structured logging & observability (this *is* your troubleshooting flow)
- JSON structured logs (`structlog` or `python-json-logger`), not print-style logging.
- **Correlation ID middleware**: generate an `X-Request-ID` per request, attach to every log line and to error responses. When a restaurant owner reports "billing failed at 9pm," you grep one ID and see the whole trace — DB call, sync attempt, everything.
- A generic **`AuditLog`** app fed by signals (`post_save`/`post_delete`) on financially or HR-sensitive models (invoices, stock adjustments, attendance edits). Non-negotiable for billing disputes and biometric audit trails later.
- Per-module health endpoints (`/health/inventory`, `/health/sync`) — cheap to add now, invaluable once you have paying tenants and need to know *what's* down before they tell you.
- Don't over-engineer log shipping at MVP stage — structured JSON to file is fine initially, as long as the *format* is consistent, so plugging into Loki/ELK later is a shipping config change, not a rewrite.

### 1.7 Offline-first sync — treat it as its own module, not a POS feature
This is the part most restaurant software gets wrong, and it's core to your "backup plan if system fails" requirement. Design:
- POS terminal (Next.js PWA) caches menu/prices locally (IndexedDB via Dexie.js) and queues transactions locally when offline.
- Every transaction gets a **client-generated UUID at creation time** — this is your idempotency key. When connectivity returns, a background sync pushes the queue to a batch endpoint (`/api/v1/sync/transactions`); server dedups by UUID.
- **Don't try to prevent conflicts client-side** (e.g., two offline terminals overselling the same stock). Detect on sync, flag for manager reconciliation, don't block the sale. This is the standard approach real-world POS systems (Toast, Square) use — false precision costs more than it's worth.
- Because this touches billing, inventory, *and* orders, build it as a shared internal service (`apps/sync/`) with a clear contract, and have each module register what it needs synced — not three different half-baked sync implementations.

---

## 2. Suggested repo structure

```
backend/
  config/                 # settings, urls, celery app
  apps/
    core/                 # tenant, users, auth, RBAC, base API mixins
    audit/                # audit log (cross-cutting)
    notifications/        # SMS/WhatsApp/email (cross-cutting)
    sync/                 # offline-sync engine (cross-cutting)
    subscriptions/        # trial/plan/SaaS billing (NOT restaurant billing)
    catalog/              # menu, categories, pricing
    inventory/            # stock, units, wastage hooks
    billing/              # POS invoices, payments (GST-aware)
    orders/               # order lifecycle, KDS
    tables/               # table/reservation mgmt
    hr/                   # staff, shifts, payroll hooks
    biometric/            # device adapters -> canonical AttendanceEvent
    waste/                # waste logs, cost reporting
    reporting/            # cross-module analytics/dashboards
  tests/
frontend/
  apps/
    dashboard/            # Next.js owner/staff dashboard
    pos/                  # Next.js PWA billing terminal (offline-capable)
    kiosk/                # customer self-order (later phase)
```

---

## 3. Module build order (respecting dependencies)

Matches your "build one module, reuse the pattern, connect the next" style:

1. **Core/Foundation** — tenant model, auth, RBAC, base API response format, error-handling middleware, correlation-ID logging, sync-engine skeleton. Everything else depends on this.
2. **Catalog (Menu)** — categories, items, pricing, variants.
3. **Inventory** — stock units, ingredient linkage, low-stock alerts. Depends on Catalog.
4. **Billing/POS** — invoice creation, GST-compliant billing, UPI/cash/card recording, offline queue wired to sync. Depends on Catalog + Inventory (deducts stock on sale).
   → **At this point you already have a sellable Tier-1 product.**
5. **Orders/KDS** — order lifecycle, kitchen display. Depends on Billing (order→invoice) + Inventory (consumption).
6. **Tables/Reservations** — depends on Orders.
7. **HR/Attendance** — staff, shifts. Mostly independent of the operational modules; connects to Core.
8. **Biometric** — device adapters (ZKTeco/ESSL typically push punches to a small local gateway you write, which forwards to your API). Keep device-specific code fully isolated behind a canonical `AttendanceEvent` schema, so swapping device brands never touches HR logic. Depends on HR.
9. **Waste management** — waste logs tied to Inventory (reason categories: expired/spoiled/prep-waste/plate-waste), cost-vs-total reporting. Depends on Inventory.
10. **Reporting/Analytics** — read-only aggregator across Billing, Inventory, HR, Waste. Build last since it just queries stabilized data.
11. **Customer-facing layer** (QR self-order, loyalty) — later phase, depends on Orders + Billing.

---

## 4. Trial & onboarding flow (technical)

1. Signup → create `Tenant(status='trial', trial_ends_at=now+14d, plan='pro_trial')`.
2. Auto-provision: seed sample menu/categories, create default admin user, trigger welcome message.
3. `OnboardingStep` model (add_menu, add_staff, first_sale...) drives a checklist UI in the dashboard — meaningfully increases activation vs. dumping someone into an empty app.
4. Celery beat scans trial tenants daily → reminder notifications at day 10/13/14.
5. **On expiry without conversion: never delete data.** Flip to `status='expired'` (read-only, upgrade prompt shown). Retain data 30–60 days before archival. A churned trial that sees their data intact converts far better than one that thinks they lost everything.
6. On conversion: payment webhook (Razorpay/UPI) flips `status='active'`, `plan=<tier>`, feature flags re-evaluate immediately — no redeploy.

---

## 5. Offline mode & disaster recovery (two separate layers)

- **Client-side (per §1.7):** billing terminal keeps working through internet/power blips, syncs on reconnect.
- **Infra-side:** automated Postgres backups (WAL archiving or scheduled dumps + off-site storage), a written restore runbook, and actually *practicing* a restore periodically — a backup you've never restored isn't a backup. Basic uptime monitoring + alerting from day one.

---

## 6. Deployment (building on what you already run)

- Containerize both backend and frontend (Docker), even for a single DigitalOcean droplet initially — makes moving to managed infra for enterprise clients later a config change, not a rewrite.
- `docker-compose` for local dev matching prod topology: nginx + gunicorn + celery worker + celery beat + redis + postgres.
- GitLab CI/CD stages: lint → test → build image → push → deploy (auto to staging on `develop`, manual approval to `main`).
- Staging environment carries seeded demo data — doubles as your sales-demo environment for trial prospects.
- Tenant routing: wildcard subdomain (`*.yourapp.com`) resolved via nginx `$host` → tenant middleware. Custom domains for white-label enterprise clients are a `TenantDomain` mapping table — defer this until an actual client asks for it.

---

## 7. Keeping consistency module-to-module while building fast

- **Fixed module template**: every Django app gets `models.py`, `serializers.py`, `permissions.py`, `services.py` (business logic, kept out of views), `selectors.py` (read/query logic), `tests/`, and a short `README.md` documenting the module's API contract and the events it emits. Apply this checklist every single time — this is what makes your Cursor prompts reusable instead of reinvented per module.
- **Domain events, not direct imports.** Billing shouldn't import Waste's models directly. Billing emits a `sale_completed` event; Inventory listens and deducts stock. This keeps modules genuinely decoupled — easier to test, easier to trace in logs (tag the log line with the event ID), and it's what makes splitting a module into its own service later actually feasible if you ever need to.
- Keep a living architecture doc per module (same pattern as your other Cursor build-prompt docs) — update it as you build, not after.

---

## 8. Realistic first sprint (tight timeframe)

- **Sprint 1 (1–2 wks):** Core — tenant, auth, RBAC, base API/error format, logging middleware, sync-engine skeleton.
- **Sprint 2 (~1 wk):** Catalog + Inventory.
- **Sprint 3 (1–2 wks):** Billing/POS — GST invoicing, UPI/cash, offline queue wired to sync, receipts.
  → **Ship-able Tier-1 product here.** Start trial onboarding with real small-shop customers while you keep building.
- **Sprint 4+:** Orders/KDS → Tables → then branch into HR/Biometric and Waste as you land bigger clients who actually need Enterprise tier.

---

## 9. India now, global-ready later — what to abstract vs. defer

**Do now (cheap today, expensive later):** currency as decimal+code, TaxProfile abstraction, UTC storage, i18n string wrapping, timezone-aware tenant settings.

**Defer until an actual client needs it:** schema-per-tenant isolation, multi-region deployment, custom-domain white-labeling, multi-currency payment processing, additional language packs beyond what you need now.
