# Plan modules

Ops-controlled feature keys per shop via `Plan` / `PlanFeature`. Never hardcode `if tenant.plan == 'enterprise'`.

**Redesigned 2026-10-29.** Every shop Admin sidebar menu and every POS / KDS tab now has exactly
one switch. Twenty switches are grouped in five areas (21 since 2026-11-15: `expenses.book`). A **core** set (the Basic preset) runs a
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
| `business` | `expenses.book` | Expenses | `billing.pos` | |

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
| `everything` | Everything | all 21 |

`expenses.book` (2026-11-15, expenses.md) is only in Everything. No migration adds it: a shop has
it only after superadmin turns it on, so every existing shop keeps it off (a shop whose set was
exactly Everything now reads "Everything except Expenses").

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
| `catalog.menu` | Admin › Menu (items, categories, sizes, add-ons, kitchen notes); POS menu grid | `/catalog/*` 403; the public shop page shows no menu |
| `billing.pos` | POS app (login, Billing, Open orders, ticket, takeaway, KOT, pay, discounts, unpaid bills, receipt); dashboard "Open POS" | `/orders/*` (except table moves and KDS), invoice create / detail / lines / pay / close / settle / discard / buyer / receipt / print / reprint, `/sync/*`, `/reporting/staff/me/` 403 |
| `billing.bills` | POS › Bills; Admin › Bills and refunds; credit-note pages | bill history list (`GET /billing/invoices/`) and every credit-note endpoint 403. Reprint of a bill stays with `billing.pos` (the POS receipt page uses it) |
| `reports.sales` | Admin › Reports; dashboard "Full reports" | `/reporting/*` 403, except the dashboard window of `/reporting/day/` (today or the last 7 days up to today, all branches) and the POS `/reporting/staff/me/` |
| `core.staff` | Admin › Staff | staff create / active / password / devices 403, and `PATCH /tenant/settings/` `waiters_can_bill`. `GET /staff/` stays open. Existing logins keep working |
| `settings.shop_profile` | Admin › Shop profile | `PATCH /tenant/settings/` of shop-profile fields 403 (§ Server gating map) |
| `settings.tax` | Admin › Tax; GST on bills | tax-profile writes 403. **New bills charge no GST**: `document_type = bill_of_supply`, tax 0 (same path as the `unregistered` regime). Closed bills never change |
| `tables.floor` | Admin › Tables; POS Floor, table chips, All tables; ticket Move / merge, Bill seat, Bill some items; dashboard "Occupied tables" | `/tables/*`, move-table / merge / move-lines / line seat 403; an order with `table_id` 403; day report leaves out `occupied_tables` |
| `tables.reservations` | Admin › Reservations; POS floor "Today's bookings" | reservation endpoints 403 |
| `orders.kds` | KDS app; dashboard KDS button; Kitchen role in Staff | `/orders/kds/` and line status (bump) 403; creating a Kitchen-role login → 400 `staff_error` |
| `hardware.print` | Admin › Printer; POS printer pill; KOT-on-send setting | printer-management endpoints 403 (agents, stations, staff job list, retry, drawer open); **no PrintJob is queued** (KOT, KOT move, bill, pre-bill, credit note, Z, drawer); the agent poll gets `[]`; `POST …/print/` → 409 `no_bill_printer`. Browser print (receipt page, original / duplicate claim) still works |
| `billing.day_close` | POS › Day; Admin › Day close | `/cashdesk/*` 403 |
| `inventory.stock` | Admin › Stock (stock, adjust, history, recipes); low-stock banner and tiles; Reports › Profit per item; Menu › recipe share | stock / recipe endpoints 403; no oversell check, no deduction at bill close, no restock on credit note, no low-stock digest; day report leaves out low stock |
| `inventory.purchasing` | Admin › Suppliers, Purchase orders, Receive stock | supplier / PO / receive endpoints 403 |
| `inventory.waste` | Admin › Waste | waste endpoints 403 |
| `inventory.transfers` | Admin › Transfers | transfer endpoints 403 |
| `staff.shifts` | Admin › Shifts; POS Clock in / out; Reports shifts panel; dashboard "Shifts open" | `/shifts/*` 403 (`/shifts/report/`, the shift list, my-days, requests and the admin fixes stay open while the attendance machine is on — staff-shifts.md § Staff app attendance; biometric punches still create shifts internally); day report leaves out `shifts_*` / `shift_hours` |
| `hr.biometric` | Admin › Attendance | `/biometric/*` 403; device push refused |
| `tenant.branches` | Admin › Branches; POS branch picker; Reports branch selector | branch create / edit / set default 403 (`GET` stays open); only one active branch |
| `reports.audit` | Admin › Audit log | `/audit/logs/` 403 (the log is still written) |
| `expenses.book` | Admin › Expenses; POS expense entry; Expenses lines in Day close and the day report | `/expenses/*` 403; day report leaves out `expenses`; entries already linked to a till still lower its expected cash (expenses.md) |

**Shared reads that stay open** even when their module is off, because always-on screens or core
screens use them:

- `GET /tenant/me/`, `GET /auth/me/`, `GET /tenant/settings/`
- `GET /print-jobs/settings/` (POS print gate)
- `GET /tax-profiles/` (menu tax picker)
- `GET /branches/`, `GET /branches/<id>/` (default-branch lookup)
- `GET /staff/` (POS, Bills and Audit staff filters)
- the admin dashboard summary: `GET /reporting/day/` for today or the last 7 days up to today, all
  branches (with Reports off, any other period or a `branch` query param is 403; the admin
  client's `X-Branch-Id` header is not a report filter and never refuses)
- `GET /shifts/report/` while the attendance machine is on (Admin › Attendance uses it)
- print-agent endpoints (poll / heartbeat / ack): they authenticate with the agent token; with
  Printers off the poll answers `[]`
- `POST /billing/invoices/<id>/print/` stays with POS billing: Printers off → 409
  `no_bill_printer`, so the POS falls back to the browser receipt page
- always on: login / logout / own devices / own password / manager PIN / handoff, Setup
  checklist (`/onboarding/*`), public pages, every `/ops/*` endpoint

**Error shape** for every module gate (`HasPlanFeature`, `required_feature` on the view):

```json
403 { "ok": false, "error": { "code": "feature_disabled", "message": "Tables is turned off for this shop.", "details": { "module": "tables.floor" } } }
```

The web shows `PlanModuleUnavailable` for it.

## Server gating map (slice 3, 2026-10-29)

One gate for every module: `HasPlanFeature` reads the view's `required_feature`. The map lives in
`backend/apps/core/module_gates.py` (`ROUTE_MODULES`, by URL name); `config/urls.py` installs it
on the views. Every `/api/v1/` route is either in `ROUTE_MODULES` or in `OPEN_ROUTES` (with the
reason), and a test fails when a new route is in neither. The gate runs after login, shop
membership and the role check, so a wrong role still gets `role_forbidden`.

`required_feature` forms: a key; a tuple (every key needed); a dict by method (`"GET"`… /
`"read"` / `"write"` / `"*"`); a callable `(request) -> spec`.

| Module | Gated (403 `feature_disabled`) |
|---|---|
| `catalog.menu` | `/catalog/*` |
| `billing.pos` | `/orders/` (list, create), `quick-sale/`, `open/`, `totals/`, `rings/`, `<id>/` and its lines, send-kitchen, cancel, bill, parcel, served, ring, quick-add / quick-remove / quick-edit, checkout, bill-preview, line void / note / discount / quantity; `POST /billing/invoices/`, `invoices/unpaid/`, `invoices/<id>/` (detail, lines, payments, close, settle, discard, pricing, receipt, receipt/print, print, buyer, no-charge, reprint); `/sync/transactions/`; `/reporting/staff/me/` |
| `billing.bills` | `GET /billing/invoices/` (bill history), `invoices/<id>/credit-notes/`, `/billing/credit-notes/*` |
| `reports.sales` | `/reporting/day/` outside the dashboard window, `/reporting/staff/`, `/reporting/service-speed/`, `/reporting/item-profit/` (also needs `inventory.stock`) |
| `core.staff` | `POST /staff/`, `/staff/<id>/active/`, `/staff/<id>/password/`, `/staff/<id>/devices/*`; `waiters_can_bill` in `PATCH /tenant/settings/` |
| `settings.shop_profile` | `PATCH /tenant/settings/` with any of: legal profile fields, `bill_footer`, `upi_*`, `tokens_enabled`, `token_max`, `packing_charge_enabled`, `prices_include_tax`, `public_page` (`manager_pin_required` / `manager_pin_skip` are superadmin-only since 2026-10-30: 403 `managed_by_support` before any switch check) |
| `settings.tax` | `POST /tax-profiles/`, `PATCH /tax-profiles/<id>/`, `POST /tax-profiles/<id>/default/` |
| `tables.floor` | `/tables/` (list, create), `/tables/<id>/`, `/tables/<id>/status/`, `/tables/floor/`; `/orders/<id>/move-table/`, `merge/`, `move-lines/`, `/orders/lines/<id>/seat/`; `POST /orders/` with `table_id` (in `create_order`) |
| `tables.reservations` | `/tables/reservations/`, `/tables/reservations/<id>/status/` |
| `orders.kds` | `/orders/kds/`, `/orders/lines/<id>/status/` |
| `hardware.print` | staff `GET /print-jobs/`, `PATCH /print-jobs/settings/`, `/print-jobs/agents/*`, `/print-jobs/stations/*`, `/print-jobs/drawer/open/`, `/print-jobs/retry/`, `/print-jobs/<id>/retry/` (`paid_bill_print` is superadmin-only since 2026-10-29, not behind a switch) |
| `billing.day_close` | `/cashdesk/*` |
| `inventory.stock` | `/inventory/items/*`, `/inventory/low-stock/*`, `/inventory/movements/`, `/inventory/recipe-components/` |
| `inventory.purchasing` | `/inventory/suppliers/*`, `/inventory/purchase-orders/*`, `/inventory/receives/*` |
| `inventory.waste` | `/inventory/waste/` |
| `inventory.transfers` | `/inventory/transfers/*` |
| `staff.shifts` | `/shifts/me/`, `/shifts/clock-in/`, `/shifts/clock-out/`; when the attendance machine is off too: `/shifts/`, `/shifts/report/`, `/shifts/my-days/`, `/shifts/requests/*`, `/shifts/<id>/` (+ `remove/`, `restore/`) |
| `hr.biometric` | `/biometric/*` (device push on `/iclock/` refused in the service) |
| `tenant.branches` | `POST /branches/`, `PATCH /branches/<id>/`, `POST /branches/<id>/default/` |
| `reports.audit` | `/audit/logs/` |
| `expenses.book` | `/expenses/*` (settings, types, list / create, detail, cancel, voucher, print, paid-to, report, salary-sheet); the ops switch `/ops/tenants/<id>/expenses/` stays open |

**Behaviour when off** (no endpoint involved):

- **Tax (GST) off:** `billing.legal.tax_context` treats an **open** bill as no-tax (same path as
  `unregistered`): `document_type = bill_of_supply`, tax 0, numbers from the `BS` series, receipt
  titled BILL OF SUPPLY with no GST rows. The open-orders preview uses the same pricing. Closed
  bills keep their document type and GST.
- **Printers off:** every enqueue (`printjobs.services`) returns nothing; `kitchen_in_use` =
  (`print_kot_on_send` **and** Printers) **or** Kitchen screen. A new print app still turns
  Printers on (§ Auto-on).
- **Day report:** `shifts_started`, `shifts_open_now`, `shift_hours` only with Shifts;
  `occupied_tables` only with Tables; `low_stock_count`, `low_stock_sample` only with Stock
  (keys absent otherwise; the dashboard uses the same report).
- **Demo seed** (`seed_kerala_cafe`, superadmin Load demo, `bootstrap_pos_demo`): tables only
  with Tables, stock + recipes only with Stock, the supplier only with Purchasing, the kitchen
  login only with Kitchen screen.
- **Public shop page:** no menu while Menu is off.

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
- `expenses.book` off: "Expense entries are kept, only hidden." (count line "N expense entries")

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
- Service: `apps.core.services.change_tenant_features`. `manage.py modules_apply_presets` uses the same service, with no actor and `reason: "modules_apply_presets"` added to the audit payload.

### Other ops endpoints

- `POST /ops/tenants/`: `preset` (`basic` default | `counter` | `restaurant` | `everything` | `custom`), optional `features[]`, optional `trial_days`.
- `PATCH /ops/tenants/<id>/`: `name`, `slug|subdomain|shop_code`, `status`, `owner_username`, `owner_email?`, `trial_days`. A trial change is audited `tenant.trial.update` `{ before, after, trial_days }` (only when the days left change).
- Shop rows (`GET /ops/tenants/`, `tenant` in responses) carry `features`, `preset` (kept for older web builds) and `describe`.
- `provision_trial_tenant()` (CLI, test fixtures) still defaults to `restaurant` (the old "small" shape); only the ops API defaults to `basic`.

Django admin shows `PlanFeature` read-only: edits go through the ops API so the cascade, blockers
and audit always apply.

## UI gating (web)

Enabled keys come from `GET /tenant/me/` (authenticated) or `GET /public/shops/<slug>/` →
`features` (public, for the POS and KDS login gates, `useHostAppModuleGate`).

**One shared features store** (`web/src/lib/shopFeatures.ts`, 2026-10-29 slice 4) for Admin, POS
and KDS, built like the POS frame cache:

- One `GET /tenant/me/` per sign-in (scope `admin|pos|kds:<slug>:<token>`), shared by every
  component; re-asked after 5 min (POS / KDS) or 60 s (Admin, checked through the cache on every
  page change). The login pages hand their `/tenant/me/` answer over (`primeShopFeatures`), so
  the first screen asks nothing.
- A device copy per shop (`localStorage` `meelmate.shop.features`, last 5 shops): a reload or an
  offline POS draws the same menus at once, then the server answer replaces it.
- Surface hooks: `useTenantFeatures` (admin), `usePosFeatures` (POS), `useKdsFeatures` (KDS).
  Each returns `status` (`loading` · `stored` · `ready` · `unknown`), `features`, `has(key)` and
  `page(keys)`.

| Situation | Item gate `has()` (menu link, tab, button, tile) | Page gate `page()` (whole page) |
|---|---|---|
| Loading, nothing on the device | hidden | "checking" (nothing mounted, no module call) |
| Device copy, server not answered yet | the copy | on if the copy has it; else "checking" (it may have just been turned on) |
| Server answered | the answer | on / off |
| Check failed, a set is known | the last known set | from that set |
| Check failed, nothing known | hidden (only always-on items) | on: the server decides, its 403 shows "Not available" |

**Gate maps** (`web/src/lib/planGates.ts`):

- `ADMIN_ROUTE_FEATURES`: one switch per admin page (sub-pages follow it, e.g.
  `/admin/bills/credit-note/*` → `billing.bills`). Menu → `catalog.menu`, Bills → `billing.bills`,
  Reports → `reports.sales`, Staff → `core.staff`, Shop profile, Tax, Tables, Reservations,
  Printer, Day close, Stock → `inventory.stock`, Suppliers / Purchase orders / Receive →
  `inventory.purchasing`, Waste → `inventory.waste`, Transfers → `inventory.transfers` (+ Stock and
  Branches), Shifts, Attendance → `hr.biometric`, Branches, Audit log. Dashboard, Setup and
  Account are not listed: always on.
- `POS_TAB_FEATURES`: Billing and Open orders → `billing.pos`, Floor → `tables.floor`, Bills →
  `billing.bills`, Day → `billing.day_close` (Account always on). `featuresForPosPath`: every POS
  page but the login needs `billing.pos`, plus its tab's switch (credit notes follow Bills).
- `POS` and `KDS` apps: `APP_MODULE`.

**Where the gates sit:**

- Admin: the shell (`AdminShell`) filters the sidebar (nothing known → Dashboard, Setup, Account
  only) and shows `PlanModuleUnavailable` (panel, "Back to dashboard") in place of a switched-off
  page's content: a deep link, an old open tab, or a 403 just now. No redirect. The credit-note
  print page (outside the shell) checks Bills itself.
- POS: one gate in the POS layout (`PosModuleGate`) for every page: POS billing off → the device
  leaves the POS and sees the unavailable screen; the page's own switch off → top bar + "Not
  available" + a way back to this device's POS home. Pages no longer ask `/tenant/me/` themselves.
- KDS: the board polls `/orders/kds/` only with Kitchen screen on.
- POS home (`posHomePath`): billing roles get the device's choice or Quick bill; never the Floor
  while Tables is off. A role that can't bill gets the Floor, or Open orders without Tables.
- Kitchen on the POS (`printGate.ts` `kitchenInUse`) = Kitchen screen, or KOT-on-send **and**
  Printers (the server's `kitchen_in_use`).
- Tax off: the counter's own estimate charges no GST (`QuickTaxContext.tax_enabled`), matching the
  server's Bill of supply; Admin › Menu hides the item tax picker and does not send
  `tax_profile_id`.

**403 `feature_disabled`:** every API client builds errors with `apiErrorFromResponse`
(`web/src/lib/apiCore.ts`), which keeps the server's message (no "no permission" prefix) and raises
the window event `meelmate:feature-disabled`. `featureDisabledModule(err)` /
`isFeatureDisabled(err)` let any page check an error. The features store drops that module at
once (every gate above reacts: the page shows "Not available", the link leaves the sidebar) and
asks `/tenant/me/` again (at most every 10 s). `printOnBillPrinter` turns a Printers refusal into
`no_bill_printer`, so the POS falls back to the browser receipt.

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
2. **`manage.py modules_preset_report`** (slice 5, read-only) — the owner reads it and approves shop by shop.
3. **`manage.py modules_apply_presets`** moves only the shops named on the command line. This replaces the planned "migration part 2": data differs per server, so an explicit, approved command is safer than a migration that guesses.

Nobody loses a switch: the proposal is the **smallest preset that keeps every switch the shop has on today** (Basic ⊂ Counter shop, Basic ⊂ Restaurant, Everything = all 20).

### `modules_preset_report` (read-only, safe on production)

```
python manage.py modules_preset_report               # every shop (platform tenant left out)
python manage.py modules_preset_report --shop <slug> # one shop
python manage.py modules_preset_report --json        # same data, machine-readable
```

Runs inside a Postgres `READ ONLY` transaction that is rolled back, so the database itself refuses any write. Code: `apps/core/module_report.py` (`proposed_preset`, `shop_report`, `build_report`, `render_text`).

One block per shop:

| Line | Meaning |
|---|---|
| Status | Trial / Active / Expired / Suspended, and days since the last closed bill ("no bills yet"). |
| Now | `describe_preset` label and "N of 20", then "core switches OFF: …" when a Basic switch is off; next line lists every switch that is on (catalog labels). |
| Proposed | Smallest preset that keeps every switch on today; "(no change)" when the set already is that preset. Counter shop and Restaurant are the same size: when both fit, the one that turns on more **in use, off** switches wins, then Restaurant. |
| Gains | Switches the move turns ON. |
| Also fits | The other same-size preset and what it would turn on. |
| Why Everything | The shop needs Everything only because of 1–2 switches the closest smaller preset lacks; the owner can choose that preset instead (those switches then go off). |
| Flags | Gained switches that change **behaviour**, not just screens: Stock (bills start reducing stock; menu items with recipes counted), Attendance machine (punches accepted; linked machines counted), Branches (branch limit lifted; active branches), Tax (GST charged on new bills, unless the tax type is Composition / Not registered), Printers (print jobs queued again; print apps counted). |
| In use, off | A switch that is off today while the shop still uses it — the server refuses it since slice 3. Window: last 14 days. Printers: print app seen or print jobs · Tables: orders on a table, else tables set up · Kitchen screen: kitchen logins, else dishes marked ready · Day close: till sessions · Stock: stock movements · Shifts: shifts · Attendance machine: an active machine called in or punched · Bills and refunds: credit notes · Reservations: upcoming bookings · Tax: closed bills with GST · Branches: more than 1 active branch. Each says "turned on by the move" or "STAYS OFF". |
| Note | Plan notes: no plan, or a plan shared with other shops (applying gives the shop its own plan). |
| Recommended | `keep as is (<Preset>)` or `move to <preset> (+N: …)`, with "— check flags" when there are flags, the Everything-only-because-of choice, and `--add <slug>=<key>` for an in-use switch that stays off. |

The summary counts keep / move per preset / flags / in-use-off and prints one `modules_apply_presets --set …` line with every proposed move (shops to keep are left out).

JSON: `{generated_at, window_days, shops[], summary}`; a shop row has `slug, name, status, status_label, plan, notes[], last_bill_at, days_since_last_bill, current[], current_labels[], current_count, total, current_label, core_off[], describe, proposed, proposed_label, keep, gains[], gains_labels[], also_fits[{preset, gains[]}], closest{preset, outside[]}|null, flags[{key, label, count, message}], in_use_off[{key, label, count, message, on_after_move}], set_arg, recommended`; `summary` has `shops, keep[], move{preset: [slug]}, with_flags[], with_in_use_off[], set_args[], apply_command`.

### `modules_apply_presets` (explicit, dry run by default)

```
python manage.py modules_apply_presets --set <slug>=<preset> [--set …] \
    [--add <slug>=<key>] [--remove <slug>=<key>] [--confirm-core-off] [--yes]
```

- `--set` basic | counter | restaurant | everything (old `small` / `big` accepted; `custom` refused). `--add` / `--remove` (repeatable) turn one switch on / off on top of the preset, or on top of today's set when the shop has no `--set`; parents come in with `--add`, children go with `--remove` (same cascade as the Modules tab).
- Prints Before → After per shop (preset label, "N of 20", turns on / off, notes, STOP lines, CORE OFF).
- Dry run unless `--yes` (`--dry-run` is the default; both together are refused). The dry run reads inside a read-only transaction.
- Refuses, and changes nothing for any shop: an unknown or platform shop, an unknown preset or key, a key in both `--add` and `--remove`, two presets for one shop, any stop-first blocker (same messages as the Modules tab), a core switch going off without `--confirm-core-off`.
- `--yes` saves every named shop in one transaction through `change_tenant_features` (row lock, blockers re-checked); a blocker that appears meanwhile refuses the whole run. AuditLog `plan.modules.update` per changed shop, actor none, payload adds `reason: "modules_apply_presets"`. A shop that would not change gets no row. Shops not named are never touched.
