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

Source of truth in code: `backend/apps/core/plan_modules.py` (the catalog field is
still called `required_in_small`; it means "locked on in the new-shop form").

Always on (not PlanFeatures): menu (categories, items, variants, modifiers), staff,
takeaway, KOT tickets, discounts, day close, reports, GST.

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
| `small` (default) | `billing.pos`, `orders.kds` — menu + billing + kitchen screen; **no** stock/inventory |
| `counter` | `billing.pos`, `hardware.print` — menu + billing + takeaway + KOT/bill printers; no kitchen screen, tables or stock |
| `big` | every module |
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
| `tables.floor` | Admin Tables, Reservations |
| `inventory.stock` | Admin Stock, Receive, Suppliers, Purchase orders, Transfers, Waste + low-stock banner |
| `tenant.branches` | Admin Branches |
| `hardware.print` | Admin Printer + topbar print badge |
| `hr.biometric` | (no cafe UI yet) |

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
