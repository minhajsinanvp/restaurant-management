# Platform ops (superadmin) — MeelMate ERP V2

MeelMate staff create trial shops and hand owners a login. Not Django admin. Not shop admin.

## Who

`User.is_superuser` (typically `createsuperuser` on any tenant). Shop owners stay `is_staff` only.

## Client

Shop admin app (`web/`) routes:

- `/superadmin/login` — username + password (no shop code)
- `/superadmin` — create shop + list trials + **new shop enquiries**
- `/superadmin/printer` — Create / Copy / Rotate print-agent tokens per shop (ops only)

Session keys (separate from shop admin):

```
meelmate.ops.token
meelmate.ops.user
```

## API (no X-Tenant-Slug)

- `POST /api/v1/ops/login/` `{ username | email, password }` → `{ token, user }`
- `GET  /api/v1/ops/tenants/` — shops (excludes platform slugs)
- `POST /api/v1/ops/tenants/` — 14-day trial + owner + default branch + tax profiles. Menu, tables, stock and staff start **empty**; `seed_demo: true` also loads the **Kerala demo pack** (categories, menu + portion prices + images, recipes → stock, tables, stock, demo staff). Opt-in since 2026-10-18 (was always on).
- `POST /api/v1/ops/tenants/<id>/seed/` — load/refresh demo on an existing shop (idempotent; re-activates cleared pack)
- `POST /api/v1/ops/tenants/<id>/clear-demo/` — soft-clear demo pack (menu, categories, tables, stock, supplier, demo staff — signed out; owner kept). Recipe links stay on the hidden items, so Load demo brings them back as they were (since 2026-10-29; before, they were deleted).
- `GET|POST /api/v1/ops/tenants/<id>/demo/` · `POST …/demo/clear/` — **full demo**: Kerala setup for every module plus 90 days of activity on a trial shop, and its clear (§ Full demo, since 2026-10-31). UI: shop page **Load demo** / **Clear demo** (the old `seed/` and `clear-demo/` stay for older web builds)
- `GET|POST /api/v1/ops/tenants/<id>/clear-data/` · `POST …/clear-data/<clear_id>/restore/` — soft-clear any shop data module by module, and restore it (§ Clear shop data)
- `GET|POST /api/v1/ops/tenants/<id>/reset/` — trial shop only: delete all test bills, orders and other activity, restart bill numbers at 1, keep menu and settings (§ Reset a shop for go-live, since 2026-10-30)
- `POST /api/v1/ops/tenants/<id>/owner-password/` `{ password }` — reset owner login
- `GET|PATCH /api/v1/ops/tenants/<id>/manager-pin/` `{ manager_pin_required: bool }` → `{ manager_pin_required, managers_with_pin }` — the shop's one Manager PIN switch (manager-approval.md § Shop setting, since 2026-10-30)
- `GET|PATCH /api/v1/ops/tenants/<id>/pos-screen/` `{ pos_top_sellers?: bool, staff_app_attendance?: bool }` → `{ pos_top_sellers, staff_app_attendance }` — show or hide the ★ Top sellers chip on the shop's POS (quick-bill.md § Short codes and top sellers; default on, since 2026-10-30); show attendance + requests in the staff phone app (staff-shifts.md § Staff app attendance; default off, since 2026-10-31). UI: shop → **POS screen** tab
- `GET|PATCH /api/v1/ops/tenants/<id>/waiter-rings/` `{ ring_food_on, ring_food_minutes, ring_table_on, ring_table_minutes, ring_parcel_on, ring_parcel_minutes }` (booleans; minutes 1–180) → the six fields — timed reminders on the order taker's app (waiter-rings.md § 1; all off by default, 15 / 20 / 20 min; since 2026-10-31). UI: shop → **Waiter rings** tab
- `POST /api/v1/ops/tenants/<id>/print-agent-token/` `{ action?: "create"|"rotate"|"confirm"|"republish", rotate?: bool }`
  - **create** — mint/show token (default)
  - **confirm** — lock after cafe Mac app built (rotate blocked; copy still ok)
  - **republish** — unlock (modal warn: old app breaks until rebuild)
  - **rotate** — new token (fails if confirmed)
- `GET|PATCH /api/v1/ops/tenants/<id>/bill-look/` → `{ bill_look: "classic"|"khamang", bill_brand_line, bill_upi_qr, bill_waiter_name }` — the shop's bill look and bill switches (receipt.md § Bill looks; `bill_waiter_name` since 2026-10-30: waiter's name on bills, default off). PATCH any subset; switches must be JSON booleans, else 400 `validation_error` naming the field; audited `tenant.settings.update`
- `GET /api/v1/ops/activity/` — every shop's audit log as plain sentences, also for shops with Audit log off (audit.md § Superadmin Activity, since 2026-10-30)
- `GET /api/v1/ops/enquiries/` — leads from unknown cafe subdomains (`shop-enquiry.md`)
- `PATCH /api/v1/ops/enquiries/<id>/` `{ status }` — `new` | `contacted` | `converted` | `closed`
CLI: `python manage.py seed_kerala_shop --slug big-day-cafe`  
Clear: `python manage.py seed_kerala_shop --slug big-day-cafe --clear`

Demo staff (shops with the demo pack loaded): password `pass12345` — usernames `cashier`, `kitchen`, `waiter`.

Create body:

```
{ slug, name, owner_username, owner_email?, password?, preset?, features?, trial_days?, seed_demo?: bool = false }
```

`owner_email` is optional (blank OK). Login uses username + password.

If `password` omitted, server generates a shop-based password:
alternating case from slug, with **2–3 specials woven in** (`@ # ! $ % * &`),
then 4 digits (e.g. `codesap-cafe` → `Co@De#Sa$PcAfE4827`).
Not a random soup and not a guessable `Slug@1234`. Response includes plaintext **once**:

```
{
  tenant: Tenant,
  owner: { username, email, role },
  login: { shop_code, subdomain, domain, url, username, email, password },
  seed: SeedSummary | null   # null unless seed_demo
}
```

List row: tenant fields + `owner_username` + `owner_email` + `days_left` + `subdomain` + `domain` + `url` + `active_since` + `paid_until` + `payment_due_in_days` (§ Yearly plan).
`days_left` / `trial_days` are set on a **trial** shop only (null on any other status since 2026-10-31: an active shop showed its leftover "10d trial left").

`PATCH /ops/tenants/<id>/` accepts any subset of:
`name`, `slug|subdomain|shop_code`, `status`, `owner_username`, `owner_email` (blank clears), `trial_days`, `paid_until`, `renew_year` + `paid_until_was`.
`trial_days` is ignored on an active shop (older web builds re-send it on every Save).
Slug rename rewrites staff Django usernames (`{slug}__{login_name}`) and dedicated `shop_<slug>` plan code.
A status change writes AuditLog `tenant.status.update` (`{ before, after }`, actor = the ops user) on the shop; no row when the status stays the same. Made active, the payload also has `trial_ends_at` (the cleared trial date) and `paid_until` (when a paid year started).

## Yearly plan

MeelMate is paid yearly. Since 2026-10-31 the superadmin sees when each paid shop was made active and when its next payment is due. **A reminder only**: nothing locks after the date (the user's choice); the superadmin sets Status to `expired` or `suspended` by hand when a client doesn't pay. The shop owner doesn't see it (not in `TenantSerializer`, `auth/me` or the setup panel); their activity log does list the status / payment rows below.

```
Tenant.active_since: date | null   # shop-local day it was first made active
Tenant.paid_until:   date | null   # next yearly payment due
payment_due_in_days: int | null    # paid_until − the shop's today; negative = overdue
```

| Event | What changes |
|---|---|
| Status → `active` (any earlier status) | `trial_ends_at` cleared. If `paid_until` is empty: `active_since` = today (if empty) and `paid_until` = today + 1 year. A shop re-activated after `suspended` / `expired` keeps its due date. |
| `PATCH { renew_year: true, paid_until_was }` | Active shop only. `paid_until` + 1 year from the **old due date** (a late payment keeps the cycle), or today + 1 year when empty. `paid_until_was` must equal the current `paid_until` (`null` when empty), else 400 "Reload…": a double click or a second tab can't add two years. AuditLog `tenant.subscription.renew` `{ before, after }`. |
| `PATCH { paid_until: "YYYY-MM-DD" }` | Any status but `trial` (400). Sets the date by hand; no row when unchanged. AuditLog `tenant.subscription.update` `{ before, after }`. `null` / bad format → 400. Not together with `renew_year`. |

Same day next year; 29 Feb → 28 Feb. Migration core.0037 cleared `trial_ends_at` on every active cafe shop and set the dates from the latest `tenant.status.update` → `active` row (its shop-local day); an active shop without such a row has none ("Set next payment date").

UI: Superadmin → shop → Shop details → **Yearly plan** (Active since, Next payment "30 Oct 2027 · in 364 days", **Paid +1 year** with a confirm, a date box + Save date); a trial shop's panel says how to start it. The Status box says what Save does ("ends the trial and sets the next payment to …"). An active shop's Modules tab has no Trial days box and Save sends only the switches. Shop cards (All shops, Overview) show one line: `10d trial left` (trial) · `Next payment 30 Oct 2027` · amber `Payment due in 12d · …` (≤ 30 days) · red `Payment overdue 3d · …` · `Set next payment date` (active, no date) · `Trial ended …` (expired). Overview counts **Payments due ≤ 30 days** (overdue included).

## Full demo

So a client sees every page with real-looking data while we present (asked 2026-10-30). Code: `core/demo_activity.py`, `core/demo_seed.py` (`seed_kerala_cafe(all_modules=True)`), model `core.DemoActivity` (core.0036).

**Load demo** — `POST /ops/tenants/<id>/demo/` `{}` → `{ tenant, seed, demo: Demo | null, skipped: null | "shop_not_trial" | "demo_loaded" | <message>, skipped_message }`

1. Setup, every module whatever its switch: Kerala menu + portion prices + images, recipes → stock, tables T1–T8, stock, supplier, logins `cashier` / `kitchen` / `waiter`. **Module switches are never changed**: an off module's page stays hidden until it is switched on, and then has data.
2. Activity, **trial shops only** (a live shop's bills are GST records; `skipped: "shop_not_trial"`) and **once** until Clear demo (`skipped: "demo_loaded"`): 90 days back from now, ~20–35 bills a day (weekends busier, breakfast / lunch / tea / dinner peaks).
   - Bills priced by the same pure `pricing.price_bill` as real ones (GST / bill of supply from the shop's Tax switch), numbered from the shop's own series in time order (gapless), Cash / UPI / Card + a few split, ~4% with a 10% "Regular customer" discount; dine-in (waiter), Counter quick bill and Takeaway with daily tokens (when tokens are on).
   - Orders with kitchen send / ready times (service speed), ~2.5% with a voided item and a few cancelled orders (voids report, audit log), ~1 full credit note per 2 weeks.
   - One cash day per day (opened 6:45 with ₹2,000 float, pay-outs like "Milk – Milma", closed 10:35 pm with a small variance) and its Z report built by the real `build_report`; today's till left open.
   - Stock: opening count, weekly deliveries as received purchase orders + goods received, sales by recipe, waste every ~4 days, two stock counts; two items end below reorder level (low-stock bar). An open and a draft purchase order. Transfers to a second outlet **Kakkanad outlet** (code `kakkanad`, active only when the Branches module is on).
   - Reservations (past seated / no-show / cancelled, next 7 days booked), clock-ins for cashier (POS) / waiter + kitchen (fingerprint) with work hours and some late days, audit rows for every bill, payment, discount, void, refund, waste and day close.
   - Live now: 3 tables in use (in kitchen / ready / bill printed), 2 paid takeaways still cooking (kitchen board), 1 unpaid Counter bill.
   - Written with `bulk_create` in one transaction: ~7 s of work for 90 days (local), well inside the 60 s request limit.

Demo:
```
{ id, loaded_at, loaded_by, days,
  summary: { bills, orders, credit_notes, cash_days, stock_moves, purchase_orders, reservations, clock_ins, audit_rows } }
```

`GET /ops/tenants/<id>/demo/` → `{ demo: Demo | null, blocked: null | "shop_not_trial" | "demo_loaded" }` — the shop page shows "Demo loaded <date> by <who>: …" under the shop name.

**Clear demo** — `POST /ops/tenants/<id>/demo/clear/` `{}` → `{ tenant, activity: { summary, numbers_rewound, tables_freed }, cleared }`

- Every activity row has an id from `d3e0d3e0-d3e0-0000-…` to `d3e0d3e0-d3e0-ffff-…`; the clear deletes exactly those, in `shop_delete.delete_order()` order, plus the shop's own rows that point at one with PROTECT (a Z report made on the demo's open till, a credit note on a demo bill). Bills, orders and everything else made by hand while presenting stay. The outlet is deleted (or switched off when something real uses it).
- Bill / credit-note counters go back to where they were when nothing was numbered after the demo (`DemoActivity.sequences`); stock `qty_on_hand` loses the demo's movements; tables with no open ticket left go free.
- Then the setup is hidden as before (`clear_kerala_cafe`). Audited `tenant.demo.load` / `tenant.demo.clear`.
- Reset for go-live deletes the demo rows with everything else and the `DemoActivity` row (group "Demo loads"), so Load demo works again after it.

## Delete a shop

`DELETE /api/v1/ops/tenants/<id>/` `{ confirm_slug }` → `{ id, slug, deleted: true }`

Permanent. Only for a shop that never issued a GST document. Checked in this order, inside one transaction with the shop row locked:

| Blocked when | 409 code |
|---|---|
| a platform staff account (`is_superuser`) belongs to the shop | `shop_has_platform_staff` |
| any bill was closed (`closed_at` set), any credit note exists, or any document number was used (`DocumentSequence.next_value > 1`) | `shop_has_bills` — keep it and suspend it instead (bills must be kept for GST) |
| status is not `suspended` | `shop_not_suspended` — suspend first, so nobody bills while it is deleted |

`confirm_slug` must equal the shop code (case-insensitive) → else 400 `validation_error`.

Deletes every row of the shop (orders, open/discarded bills, menu, stock, tables, staff, devices, print jobs…), its own `shop_<slug>` plan when no other shop uses it, and `media/catalog/<tenant_id>/` after commit. AuditLog rows stay (their `tenant` becomes null). Writes AuditLog `tenant.delete` (no tenant; `object_id` = old tenant id; payload: slug, name, status, created_at, owner_username, deleted row counts per model).

Every shop row (list + PATCH) carries `delete_blocked: null | "shop_has_platform_staff" | "shop_has_bills" | "shop_not_suspended"` so the UI can explain before anyone types the code. Superadmin shop page → **Shop details** → **Delete shop** panel.

## Clear shop data (soft)

Superadmin shop page → **Shop details** → **Clear data** panel (above Delete shop). Hides a shop's data module by module, for any shop status. Nothing is deleted: rows get `is_active=false`, exactly as the shop admin's own Remove does, and every clear can be restored once.

```
GET  /api/v1/ops/tenants/<id>/clear-data/
  → { modules: ClearModule[], open_table_tickets: int, history: ShopDataClear[] }   # history: newest 10
POST /api/v1/ops/tenants/<id>/clear-data/  { modules: string[], confirm_slug }
  → 201 { clear: ShopDataClear }
POST /api/v1/ops/tenants/<id>/clear-data/<clear_id>/restore/
  → 200 { clear: ShopDataClear }

ClearModule   { key, label, hint, count, summary }   # count = active rows a clear would hide now;
                                                     # summary e.g. "6 categories · 42 menu items"
ShopDataClear { id, modules: string[], counts: { <module>: int }, created_at, cleared_by: string | null,
                restored_at: string | null, restored_by: string | null,
                restore_counts: { <module>: int }, restore_notes: string[] }
```

Modules run in this order, inside one transaction with the shop row locked:

| key | Hides | Kept / rules |
|---|---|---|
| `menu` | categories, menu items | Sizes and recipe links stay on the hidden items. Item quick codes are released (as Remove does) and saved; restore puts each back when no active item uses it. |
| `addons` | add-on groups | Options stay inside the hidden group. |
| `kitchen_notes` | kitchen note presets | Restore stops at the 40-active limit. |
| `tables` | tables (status → `free`, blocked stays blocked) | 409 `tables_in_use` while any table has an open ticket. |
| `stock` | stock items | The recipe links that use them are taken off and saved in the clear, then put back on restore. A hidden stock item would otherwise still block sales ("Insufficient stock for …") that nobody can top up. |
| `suppliers` | suppliers | — |
| `staff` | staff logins, signed out on every device | Owner and MeelMate staff (`is_superuser`) logins. |
| `branches` | branches | The default branch. |
| `tax_rates` | GST rates | The default rate, and any rate an active menu item still uses (`menu` runs first, so ticking both frees them). |

Never touched: orders, bills, credit notes, cash desk, stock movements, purchase orders / receipts / transfers, reservations, attendance, print jobs, audit log, shop settings.

Restore switches back on exactly the rows that clear hid and that are still off (the owner may have re-added some). Skipped rows are listed in `restore_notes` in plain words: a quick code another item took, kitchen notes over the limit, a recipe link whose item or stock is gone or already linked.

Errors: 400 `validation_error` (no or unknown module, wrong `confirm_slug`, platform shop); 409 `tables_in_use`; 409 `already_restored`; 404 `not_found`.

Audit: `tenant.data.clear` (payload `modules`, `counts`) and `tenant.data.restore` (`modules`, `counts`, `notes`), tenant = the shop, actor = the ops user, object = the `ShopDataClear` row. `ShopDataClear` (core, tenant-owned) keeps the hidden row ids, released codes and recipe links, so it is deleted with the shop.

## Reset a shop for go-live

Superadmin shop page → **Shop details** → **Reset for go-live** panel (between Clear data and Delete shop). For a trial shop that billed while it was being set up: the test bills, orders and other activity are **deleted for good** (not hidden), bill and token numbers start again at 1, and the menu, settings and printers stay. Since 2026-10-30.

```
GET  /api/v1/ops/tenants/<id>/reset/
  → { blocked: null | "shop_not_trial", groups: ResetGroup[], staff_logins: int, next_bill_no: int | null }
POST /api/v1/ops/tenants/<id>/reset/  { confirm_slug, remove_staff?: bool = false }
  → 200 { reset: { groups: ResetGroup[], staff_removed: int, stock_items_zeroed: int, tables_freed: int } }

ResetGroup  { key, label, count }   # GET: rows that would go now; POST: rows that went
                                    # keys: bills, orders, credit_notes, cash_desk, expenses, stock_activity,
                                    #       reservations, attendance, print_jobs, sync, audit_log
```

`staff_logins` = logins other than the owner(s) and MeelMate staff (`is_superuser`). `next_bill_no` = the next bill number the shop would print now (null before its first bill).

| Wiped (deleted) | Models |
|---|---|
| Bills | `Invoice`, `InvoiceLine`, `Payment` |
| Orders | `Order`, `OrderLine`, `OrderTable`, `TokenSequence` (token numbers restart at 1) |
| Credit notes | `CreditNote`, `CreditNoteLine` |
| Cash desk | `CashSession`, `CashMovement`, `ZReport` |
| Expenses (since 2026-11-15) | `Expense` (vouchers restart at V-0001 with the running numbers) — expenses.md |
| Stock activity | `StockMovement`, `PurchaseOrder(Line)`, `StockReceive(Line)`, `StockTransfer(Line)`; every stock item's quantity → 0 |
| Reservations | `Reservation` |
| Promoted dish history (since 2026-10-31) | `MenuItemPromotion` (a dish promoted now stops being promoted) — promote-item.md |
| Attendance | clock-ins `StaffShift`, punches `AttendanceEvent` |
| Print jobs, offline sync | `PrintJob`, `SyncTransaction`, `IdempotencyRecord` |
| Audit log rows (since 2026-10-30, group `audit_log`) | every `AuditLog` row of the shop except `tenant.reset` rows (so the log always shows when a shop was reset); the dashboard Voids tile, Reports and Admin → Audit log start empty. `AuditLog` links to the shop with SET_NULL, so it is outside `WIPED` / `KEPT` |
| Staff logins (only with `remove_staff`) | every `User` of the shop except owners and `is_superuser`; their sign-ins go with them |

Restarted: bill and credit note numbers (every `DocumentSequence.next_value` → 1; the rows, and so a branch's own series letters, stay).

Kept: shop and its settings, branches, owner login(s), menu (categories, items, sizes, add-ons, kitchen notes, recipe links), GST rates, tables (status → `free`, blocked stays blocked), stock items and suppliers, printer stations, print settings and the print app (same token, nothing to reinstall), attendance devices and settings, staff consent and work hours, expense types, the voucher print switch and monthly salaries, Clear data history, the audit rows of earlier resets.

Every shop-owned model must be listed as wiped or kept in `apps/core/shop_reset.py`; a test fails for a new model that is in neither list.

Rules, checked in one transaction with the shop row locked:

| Blocked when | Error |
|---|---|
| shop status is not `trial` (a live or expired shop's bills are GST records) | 409 `shop_not_trial` |
| `confirm_slug` is not the shop code (case-insensitive) | 400 `validation_error` |
| platform shop | 400 `forbidden` |

Audit: `tenant.reset`, tenant = the shop, actor = the ops user, object = the shop; payload `remove_staff`, `deleted` (row counts per model), `staff_removed`, `sequences_reset`, `stock_items_zeroed`, `tables_freed`; `deleted["audit.AuditLog"]` = log rows removed. The reset's own row is written after the log is cleared, so it is the first row of the shop's new log.

Shops reset before 2026-10-30 kept their log, so their test voids still showed on the dashboard. One-off, run on the server (dry run unless `--yes`):

```
python manage.py clear_log_before_reset <shop code>          # shows the rows from before the latest reset
python manage.py clear_log_before_reset <shop code> --yes    # deletes them; audited tenant.reset.log_cleared { deleted, reset_at }
```

It deletes only log rows written before the shop's latest `tenant.reset` (never reset rows, bills or anything after the reset); a shop that was never reset → error.

The panel says to run it only when no counter is billing: a counter that is offline with unsent bills would send them again after the reset.

`shop_code` is the login slug. `subdomain` is the host label (`{subdomain}.{domain}`). They match today but are returned as separate fields.

Shop detail UI: editable details, per-line copy, copy-all handoff block, WhatsApp share (link + shop code + username + password).

## Owner trial login

Preferred: `https://{shop_code}.meelmate.in/admin/login` (username + password; no shop code field).  
Apex fallback: `/admin/login?slug=&username=` still works and asks for shop code.

## Bootstrap

`manage.py bootstrap_ops_admin --username meelmate --password '…'`
Internal email defaults to `meelmate@meelmate.in`.

Creates (or, when that login already exists, updates the password of) a superuser in the MeelMate staff tenant: the first of `PLATFORM_SLUGS = ("platform", "danvelo")` that exists, else a new `platform`. On prod that is `danvelo`. It prints both logins:

- Superadmin (`/superadmin`): the plain `--username`, no shop code.
- Django admin (`https://api.meelmate.in/admin/`): the full Django username `<tenant>__<username>`, e.g. `danvelo__minhaj`.

Since 2026-10-30 it prints the real tenant (before, it always said `tenant=platform`).

## Unknown subdomain

Cafe host with no matching `Tenant` → enquiry form (not login). See `shop-enquiry.md`.

## Unknown subdomain

Cafe host with no matching `Tenant` → enquiry form (not login). See `shop-enquiry.md`.

## Out of this slice

- Self-serve public signup, Razorpay convert, email invite
- Email notify on new enquiry
