# Plan modules

Ops-controlled feature keys per shop via `Plan` / `PlanFeature`. Never hardcode `if tenant.plan == 'enterprise'`.

## Catalog

| Key | Label | Depends on | Locked on when creating a shop |
|-----|--------|------------|-------------------|
| `billing.pos` | Billing / POS | — | yes |
| `orders.kds` | Kitchen screen (KDS) | `billing.pos` | — |
| `tables.floor` | Tables / floor | `billing.pos` | — |
| `inventory.stock` | Stock / inventory | — | — |
| `hardware.print` | Printers (KOT & bill) | `billing.pos` | — |
| `tenant.branches` | Multi-branch | — | — |
| `hr.biometric` | Biometric HR | — | — |
| `tables.reservations` | Reservations (page) | `tables.floor` | — |
| `staff.shifts` | Staff shifts (page) | — | — |
| `billing.bills` | Bills & refunds (page) | `billing.pos` | — |
| `billing.day_close` | Day close: X/Z, cash count (page) | `billing.pos` | — |
| `reports.audit` | Audit log (page) | — | — |
| `settings.shop_profile` | Shop profile: GSTIN, bill header, bill settings (page) | — | — |
| `settings.tax` | Tax rates (page) | — | — |

Source of truth in code: `backend/apps/core/plan_modules.py` (the catalog field is
still called `required_in_small`; it means "locked on in the new-shop form").

Always on (not PlanFeatures): dashboard, menu (categories, items, variants, modifiers), staff,
reports, account (own password), takeaway, KOT tickets, discounts, GST.

## Admin page modules (2026-10-19)

The rows marked "(page)" were always-on Admin pages until 2026-10-19. Each is now a module
(`group: "page"` in `GET /ops/modules/`, shown under **Admin pages** in superadmin) so a small
shop's sidebar can be just Dashboard · Tables · Menu management · Staff · Reports · Printer.

- Migration core 0024 switched them **on for every existing plan** (no shop lost a page),
  except a page whose parent the plan doesn't have (Reservations without Tables; Bills / Day
  close without Billing). New shops get them from their preset.
- Gating is UI-only like the other modules: Admin nav + deep-link redirect
  (`ADMIN_ROUTE_FEATURES` in `web/src/lib/planGates.ts`), the dashboard "Shifts open" tile, POS
  floor **Day** / **Bills** buttons and the `/pos/day` / `/pos/bills` pages. The APIs behind
  them are not gated yet (follow-up with the other modules).
- Onboarding drops the `shop_profile` step when `settings.shop_profile` is off, so the
  GSTIN / tax type is then superadmin's job (turn the page on, or set it for the shop).
- Account stays always on: it is the user's own password, not a shop feature.

**KOT vs KDS.** A KOT (kitchen order ticket) is part of `billing.pos`: sending lines
to the kitchen always creates the KOT and queues its print jobs. `orders.kds` is only
the kitchen *screen*. A shop with a KOT printer and no kitchen screen runs
`billing.pos` + `hardware.print` with `orders.kds` off. `hardware.print` gives access
to printer setup (agent pairing, stations, KOT routing).

## Cascade

- Disable parent → recursively disable dependents.
- Enable child → auto-enable required parents.
- Server enforces; ops UI mirrors for snappy toggles.

## Presets

| Preset | Modules |
|--------|---------|
| `small` (default) | `billing.pos`, `orders.kds`, `tables.floor`, `hardware.print`: sidebar is Dashboard · Tables · Menu management · Staff · Reports · Printer, plus POS and kitchen screen; no stock and no extra admin pages (since 2026-10-19; was billing + kitchen screen) |
| `counter` | `billing.pos`, `hardware.print` + the pages counter shops always had (`staff.shifts`, `billing.bills`, `billing.day_close`, `reports.audit`, `settings.shop_profile`, `settings.tax`); no kitchen screen, tables or stock |
| `big` | every module and page |
| `custom` | any set after toggles (inferred when not equal to a preset) |

## Per-tenant plan

Each cafe gets its own `Plan` (`shop_<slug>`). Edits never affect other shops. Tenants still on shared `pro_trial` are forked on first feature edit.

## Trial days

- Default: **14**
- Ops may set `trial_days` (1–365) on create or PATCH; `trial_ends_at = now + trial_days`.

## Ops API

- `GET /ops/modules/` — catalog + presets
- `POST /ops/tenants/` — `preset` (`small` | `counter` | `big` | `custom`), optional `features[]`, optional `trial_days`
- `GET|PATCH /ops/tenants/<id>/features/`
- `PATCH /ops/tenants/<id>/` — `name`, `slug|subdomain|shop_code`, `status`, `owner_username`, `owner_email?`, `trial_days`

## UI gating (web)

Disabled modules must not appear in shop surfaces. Source: enabled keys from
`GET /tenant/me/` (authenticated) or `GET /public/shops/<slug>/` → `features`
(public, for login gates).

| Key | Hidden when off |
|-----|-----------------|
| `billing.pos` | Entire POS (`/pos/*` login + floor) |
| `orders.kds` | Entire KDS (`/kds/*` login + board) |
| `tables.floor` | Admin Tables (and Reservations through `tables.reservations`) |
| `inventory.stock` | Admin Stock, Receive, Suppliers, Purchase orders, Transfers, Waste + low-stock banner |
| `tenant.branches` | Admin Branches |
| `hardware.print` | Admin Printer + topbar print badge |
| `hr.biometric` | (no cafe UI yet) |
| `tables.reservations` | Admin Reservations |
| `staff.shifts` | Admin Shifts + dashboard "Shifts open" tile |
| `billing.bills` | Admin Bills & refunds, POS **Bills** button + `/pos/bills` |
| `billing.day_close` | Admin Day close, POS **Day** button + `/pos/day` |
| `reports.audit` | Admin Audit log |
| `settings.shop_profile` | Admin Shop profile (and the onboarding step) |
| `settings.tax` | Admin Tax |

Shop admin nav filters in `AdminShell`; deep links to a gated path redirect to
`/admin`. Onboarding omits steps that need a disabled module.

## Server behaviour when off

Apart from hiding screens, these modules change server behaviour:

| Key | When off |
|-----|----------|
| `inventory.stock` | Recipes are ignored: no oversell check when adding lines or bill items, no stock deduction at bill close, no restock on a credit note, no low-stock digest. Stock is **not** back-filled when the module is turned on again; recount via Admin → Stock first. Bills opened while off deduct at close once it is back on, and closing fails with "Insufficient stock" if on-hand is short (fix the count, then close). |
| `tenant.branches` | Only one active branch. |

The other modules are hidden in the UI only; server-side endpoint gating is a follow-up.

## Auto-on (2026-10-18)

| Key | Switched on when | Audit |
|-----|------------------|-------|
| `hardware.print` | A print app registers a **new** `agent_id` for the shop (first heartbeat or first station-aware poll creates its `PrintAgent` row) and the module is off | `plan.modules.auto_enable` `{ module, agent_id, reason: "print_agent_registered" }`, no actor |

Printing never needed the module (it only hides Admin → Printer), so a shop could print with no
screen to manage its printers. Only a new agent row switches it on: after superadmin turns the
module off, the shop's existing print apps never turn it back on (a newly installed one does).
Other modules stay as set; parents cascade in (`billing.pos`). A shop with no plan is left alone.
Helper: `apps.core.services.enable_tenant_feature`.
