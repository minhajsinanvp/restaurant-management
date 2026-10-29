# Plan modules

Ops-controlled feature keys per shop via `Plan` / `PlanFeature`. Never hardcode `if tenant.plan == 'enterprise'`.

**Redesigned 2026-10-29.** Every shop Admin sidebar menu and every POS / KDS tab now has exactly
one switch. Twenty switches are grouped in five areas. A **core** set (the Basic preset) runs a
basic shop; turning a core switch off is allowed but needs an explicit confirm. Switches are now
**enforced by the server** (403 `feature_disabled`), not only hidden in the UI.

Source of truth in code: `backend/apps/core/plan_modules.py`. The web reads the catalog from
`GET /ops/modules/`; it does not keep its own copy.

## Catalog

| Area | Key | Label | Needs | Core |
|---|---|---|---|---|
| `core` | `catalog.menu` | Menu | — | yes |
| `core` | `billing.pos` | POS billing | `catalog.menu` | yes |
| `core` | `billing.bills` | Bills and refunds | `billing.pos` | yes |
| `core` | `reports.sales` | Reports | `billing.pos` | yes |
| `core` | `core.staff` | Staff | — | yes |
| `core` | `settings.shop_profile` | Shop profile | — | yes |
| `core` | `settings.tax` | Tax (GST) | — | yes |
| `restaurant` | `tables.floor` | Tables | `billing.pos` | |
| `restaurant` | `tables.reservations` | Reservations | `tables.floor` | |
| `restaurant` | `orders.kds` | Kitchen screen | `billing.pos` | |
| `restaurant` | `hardware.print` | Printers | `billing.pos` | |
| `restaurant` | `billing.day_close` | Day close | `billing.pos` | |
| `stock` | `inventory.stock` | Stock | `catalog.menu` | |
| `stock` | `inventory.purchasing` | Purchasing | `inventory.stock` | |
| `stock` | `inventory.waste` | Waste | `inventory.stock` | |
| `stock` | `inventory.transfers` | Transfers | `inventory.stock`, `tenant.branches` | |
| `team` | `staff.shifts` | Shifts | `core.staff` | |
| `team` | `hr.biometric` | Attendance machine | `core.staff` | |
| `business` | `tenant.branches` | Branches | — | |
| `business` | `reports.audit` | Audit log | — | |

New keys on 2026-10-29: `catalog.menu`, `core.staff`, `reports.sales`, `inventory.purchasing`,
`inventory.waste`, `inventory.transfers`. Removed catalog fields: `required_in_small`, `group`
(replaced by `core`, `area`).

**Always on, no switch:** Admin Dashboard, Setup checklist, Account (own password and manager
PIN), POS Account. Tabs inside a page follow their page (no own switch); exceptions that follow
another module are listed under *What each switch covers*.

## Cascade (one click)

- Turn a switch **off** → every switch that needs it (recursively) turns off too.
- Turn a switch **on** → every switch it needs (recursively) turns on too.
- `resolve_features()` normalises any set the same way (parents in, orphans out). The server
  always enforces; the superadmin UI only previews.

## Presets

| Code | Label | Modules |
|---|---|---|
| `basic` (default for new shops) | Basic | the 7 core switches |
| `counter` | Counter shop | Basic + `hardware.print`, `billing.day_close`, `staff.shifts`, `reports.audit` |
| `restaurant` | Restaurant | Basic + `tables.floor`, `orders.kds`, `hardware.print`, `billing.day_close` |
| `everything` | Everything | all 20 |

Old codes are still accepted on input: `small` → `restaurant`, `big` → `everything`.

**Describing a set** (`describe_preset(enabled)`):

```json
{ "preset": "restaurant" | "custom" | ..., "base": "restaurant" | "everything" | null, "extras": ["staff.shifts"], "missing": [], "label": "Restaurant + 1 extra" }
```

Rules, in order (owner's choice, 2026-10-29):

1. **Exact preset:** `preset` = `base` = that code, label = the preset name ("Basic").
2. **1–2 switches off from Everything:** `base: "everything"`, `missing` = the off switches, label "Everything except Attendance machine" / "Everything except Tax (GST) and Attendance machine".
3. **Otherwise:**
   - `base` is the largest preset fully inside the set. On a tie, Restaurant wins over Counter shop (both have 11 switches).
   - `extras` = set − base; label "Restaurant + 2 extras".
   - `base: null`, label "Custom", when no preset fits (for example a core switch is off).

`preset` is the exact match or `custom`. `missing` is empty except in rule 2.

## What each switch covers

These are the `affects` lines shown in the popup.

| Key | When off: disappears for the shop | Server when off |
|---|---|---|
| `catalog.menu` | Admin › Menu (items, categories, sizes, add-ons, kitchen notes); POS menu grid | catalog endpoints 403 |
| `billing.pos` | POS app (login, Billing, Open orders, ticket, takeaway, KOT, pay, discounts, unpaid bills, receipt); dashboard "Open POS" | order / invoice-create / pay / quick-sale endpoints 403 |
| `billing.bills` | POS › Bills; Admin › Bills and refunds; credit-note pages | bill history, reprint, credit-note endpoints 403 |
| `reports.sales` | Admin › Reports; dashboard "Full reports" | `/reporting/*` 403 (dashboard summary stays open) |
| `core.staff` | Admin › Staff | staff create / edit / delete 403. Existing logins keep working |
| `settings.shop_profile` | Admin › Shop profile | PATCH of shop-profile fields 403 |
| `settings.tax` | Admin › Tax; GST on bills | tax-profile writes 403. **New bills charge no GST**: `document_type = bill_of_supply`, tax 0 (same path as the `unregistered` regime). Closed bills never change |
| `tables.floor` | Admin › Tables; POS Floor, table chips, All tables; ticket Move / merge, Bill seat, Bill some items; dashboard "Occupied tables" | `/tables/*` 403 |
| `tables.reservations` | Admin › Reservations; POS floor "Today's bookings" | reservation endpoints 403 |
| `orders.kds` | KDS app; dashboard KDS button; Kitchen role in Staff | `/orders/kds/*` 403 |
| `hardware.print` | Admin › Printer; POS printer pill; KOT-on-send setting | printer-management endpoints 403; **no PrintJob is queued** (KOT, bill, Z, drawer). Browser print still works |
| `billing.day_close` | POS › Day; Admin › Day close | `/cashdesk/*` 403 |
| `inventory.stock` | Admin › Stock (stock, adjust, history, recipes); low-stock banner and tiles; Reports › Profit per item; Menu › recipe share | stock / recipe endpoints 403; no oversell check, no deduction at bill close, no restock on credit note, no low-stock digest; day report leaves out low stock |
| `inventory.purchasing` | Admin › Suppliers, Purchase orders, Receive stock | supplier / PO / receive endpoints 403 |
| `inventory.waste` | Admin › Waste | waste endpoints 403 |
| `inventory.transfers` | Admin › Transfers | transfer endpoints 403 |
| `staff.shifts` | Admin › Shifts; POS Clock in / out; Reports shifts panel; dashboard "Shifts open" | `/shifts/*` 403 (biometric punches still create shifts internally) |
| `hr.biometric` | Admin › Attendance | `/biometric/*` 403; device push refused |
| `tenant.branches` | Admin › Branches; POS branch picker; Reports branch selector | branch create / edit 403; only one active branch |
| `reports.audit` | Admin › Audit log | `/audit/logs/` 403 (the log is still written) |

**Shared reads that stay open** even when their module is off, because always-on screens or core
screens use them:

- `GET /tenant/me/`, `GET /auth/me/`, `GET /tenant/settings/`
- `GET /print-jobs/settings/` (POS print gate)
- `GET /tax-profiles/`
- `GET /branches/` (default-branch lookup)
- staff list reads used by POS
- the admin dashboard summary
- print-agent endpoints (poll / heartbeat / ack): they authenticate with the agent token, and with Printers off there are simply no jobs

**Error shape** for every module gate (`HasPlanFeature`, `required_feature` on the view):

```json
403 { "ok": false, "error": { "code": "feature_disabled", "message": "Tables is turned off for this shop.", "details": { "module": "tables.floor" } } }
```

The web shows `PlanModuleUnavailable` for it.

## Stop-first checks (blockers)

A change is refused while any blocker applies. A blocker applies to every key that turns off,
including keys turned off by the cascade.

| Key | When | Code | Message |
|---|---|---|---|
| `tables.floor` off | open orders on a table | `open_table_tickets` | Close N open table tickets first. |
| `billing.day_close` off | an open till (cash session) | `till_open` | Close today's till first. |
| `tenant.branches` off | more than one active branch | `extra_branches` | Turn off extra branches first (keep one). |
| `settings.tax` off | GSTIN set and regime `regular` or `specified_premises` | `gst_registered` | This shop is GST registered. Change its tax type to "Not GST registered" or "Composition" first. |
| `settings.tax` off **or on** | open bills (open orders or unpaid invoices) | `open_bills` | Close or settle N open bills first, so no bill changes GST halfway. |

**Notes** (shown, never blocking):

- `inventory.stock` **on**: "Count stock first: levels were not updated while Stock was off."
- `hardware.print` off: "Bills still print from the browser."
- `settings.tax` off: "New bills print as Bill of supply with no GST."
- `core.staff` off: "Existing staff logins keep working."
- `reports.audit` off: "The log is still written, only hidden."
- `catalog.menu` off: "Menu items are kept, only hidden."
- `orders.kds` off: "KOT still prints if Printers is on."
- `settings.shop_profile` off: "The owner can't change GSTIN, bill header, tokens, parcel charge, UPI QR or bill footer."

**Data is never deleted** by a switch. Turning it back on brings the data back. Clear data
(`shop-data-clear`) is a separate tool.

## Per-tenant plan

Each cafe gets its own `Plan` (`shop_<slug>`). Edits never affect other shops. Tenants still on
shared `pro_trial` are forked on first feature edit. A shop with no plan has every module off;
migration core 0031 (2026-10-29) gives every plan-less shop its own plan.

## Trial days

- Default: **14**
- Ops may set `trial_days` (1–365) on create or PATCH; `trial_ends_at = now + trial_days`.

## Ops API

### `GET /ops/modules/`

```json
{
  "catalog": [
    { "key": "tables.floor", "label": "Tables", "area": "restaurant", "core": false,
      "depends_on": ["billing.pos"], "affects": ["Admin › Tables", "..."], "note": "" }
  ],
  "areas": [ { "key": "core", "label": "Core: basic shop" }, { "key": "restaurant", "label": "Restaurant" },
             { "key": "stock", "label": "Stock" }, { "key": "team", "label": "Team" }, { "key": "business", "label": "Business" } ],
  "presets": { "basic": ["..."], "counter": ["..."], "restaurant": ["..."], "everything": ["..."] },
  "preset_labels": { "basic": "Basic", "counter": "Counter shop", "restaurant": "Restaurant", "everything": "Everything" },
  "default_preset": "basic",
  "default_trial_days": 14
}
```

### `GET /ops/tenants/<id>/features/`

`{ preset, describe, features[], catalog[], modules[{...catalog row, enabled}] }`

### `POST /ops/tenants/<id>/features/preview/`

The body is the same as PATCH. Nothing is saved.

```json
{
  "before": ["..."], "after": ["..."],
  "turn_on": ["..."], "turn_off": ["..."],
  "core_off": ["billing.pos"],
  "describe": { "preset": "custom", "base": null, "extras": [], "label": "Custom" },
  "screens_off": [ { "key": "tables.floor", "label": "Tables", "affects": ["..."] } ],
  "screens_on":  [ { "key": "...", "label": "...", "affects": ["..."] } ],
  "blockers": [ { "key": "tables.floor", "code": "open_table_tickets", "message": "Close 2 open table tickets first.", "count": 2 } ],
  "notes": [ { "key": "hardware.print", "message": "Bills still print from the browser." } ],
  "counts": [ { "key": "tables.floor", "label": "tables", "count": 14 } ],
  "can_save": false,
  "needs_core_confirm": true
}
```

`counts` lists the data that will be kept but hidden, for keys in `turn_off` (rows with 0 are left
out). Lists of keys are in catalog order.

### `PATCH /ops/tenants/<id>/features/`

- Body: `features[]` (full set) | `enabled{key: bool}` (applied on top of current) | `preset`, plus optional `confirm_core_off: true`.
- `409 module_blocked` with `details.blockers[]` when any blocker applies.
- `400 core_confirm_required` with `details.core_off[]` when a core switch turns off without `confirm_core_off: true`.
- On success it writes AuditLog `plan.modules.update` `{ before, after, turn_on, turn_off, preset }` with the superadmin as actor, and returns the GET payload plus `tenant`. A save that changes nothing writes no row.
- Checks and write run in one transaction with the shop row locked.

### Other ops endpoints

- `POST /ops/tenants/`: `preset` (`basic` default | `counter` | `restaurant` | `everything` | `custom`), optional `features[]`, optional `trial_days`.
- `PATCH /ops/tenants/<id>/`: `name`, `slug|subdomain|shop_code`, `status`, `owner_username`, `owner_email?`, `trial_days`. A trial change is audited `tenant.trial.update` `{ before, after, trial_days }` (only when the days left change).
- Shop rows (`GET /ops/tenants/`, `tenant` in responses) carry `features`, `preset` (kept for older web builds) and `describe`.
- `provision_trial_tenant()` (CLI, test fixtures) still defaults to `restaurant` (the old "small" shape); only the ops API defaults to `basic`.

Django admin shows `PlanFeature` read-only: edits go through the ops API so the cascade, blockers
and audit always apply.

## UI gating (web)

Enabled keys come from `GET /tenant/me/` (authenticated) or `GET /public/shops/<slug>/` →
`features` (public, for the POS and KDS login gates). All shop surfaces share one cached
features hook.

- While loading, gated items stay hidden.
- On error, the last known set is used.
- Admin nav filters by `ADMIN_ROUTE_FEATURES` (`web/src/lib/planGates.ts`); deep links to a gated path redirect to `/admin`.
- POS tabs filter by the POS tab map.
- Any 403 `feature_disabled` shows `PlanModuleUnavailable`.

## Auto-on (2026-10-18)

| Key | Switched on when | Audit |
|---|---|---|
| `hardware.print` | A print app registers a **new** `agent_id` for the shop (first heartbeat or first station-aware poll creates its `PrintAgent` row) and the module is off | `plan.modules.auto_enable` `{ module, agent_id, reason: "print_agent_registered" }`, no actor |

- Only a new agent row switches it on. After superadmin turns the module off, the shop's existing print apps never turn it back on; a newly installed one does.
- Parents cascade in (`billing.pos`, `catalog.menu`).
- A shop with no plan is left alone.
- Helper: `apps.core.services.enable_tenant_feature`.

## Moving live shops to presets (2026-10-29)

1. **Migration part 1** (ships first, safe):
   - adds the six new keys to every plan, on wherever that screen was visible before:
     - menu, staff, reports and tax: on for every shop;
     - purchasing and waste: on where stock is on;
     - transfers: on where stock and branches are on;
   - gives plan-less shops a plan.
   - No shop loses a screen. Shops that had the Tax page off gain it, because Tax off now means no GST and every live shop charges GST today.
2. **`manage.py modules_preset_report`** (dry run) prints, for each shop:
   - current switches;
   - the smallest preset that keeps all of them;
   - what the shop would gain;
   - **behaviour flags**: stock deduction, attendance machine, branch limit.
3. **Migration part 2** moves each shop to its approved preset. It runs only after the owner approves the report.
