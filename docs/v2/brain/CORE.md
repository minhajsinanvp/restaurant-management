# MeelMate ERP V2 Core (living)

## Models (Sprint 1)

- `Tenant` — status (trial/active/expired), plan, timezone, currency_code, trial_ends_at, `onboarding_dismissed_at`
- `Branch` — multi-location under tenant; default `main`; types `docs/v2/types/branches.md`
- `TenantAwareModel` — abstract; `tenant` FK + scoped manager
- `User` — custom user; belongs to tenant; role; shop handle `login_name`; Django `username` = `{slug}__{login_name}` (email optional)
- `Plan` / `PlanFeature` — 20 module switches per shop plan in 5 areas (catalog `apps/core/plan_modules.py`; core set = Basic preset; presets basic/counter/restaurant/everything/custom, old small/big accepted; `tenant.branches` for 2nd+ shop; `inventory.stock` off ⇒ recipes ignored server-side). `Tenant.has_feature` caches the enabled set once per request (`request.tenant` only, opt-in via `enable_feature_cache()`). Ops: `GET /ops/modules/`, `…/features/` (PATCH: 409 `module_blocked`, 400 `core_confirm_required`, audit `plan.modules.update`), `POST …/features/preview/`; stop-first checks + kept-data counts in `apps/core/module_checks.py`. Django admin PlanFeature read-only. **Server enforces every switch** (2026-10-29): `HasPlanFeature` + `apps/core/module_gates.py` (`ROUTE_MODULES` / `OPEN_ROUTES`, installed from `config/urls.py`) → 403 `feature_disabled` `details.module`; Printers off = no PrintJob; Tax off = Bill of supply on open bills; day report / demo seed / public page follow the switches. Moving live shops (2026-10-29 slice 5): `manage.py modules_preset_report` (read-only shop-by-shop proposal: smallest preset that keeps every switch, gains, behaviour flags, in-use-but-off; `--shop`, `--json`; `apps/core/module_report.py`) and `manage.py modules_apply_presets` (`--set slug=preset`, `--add/--remove slug=key`, dry run unless `--yes`, same service/blockers/audit as the Modules tab, `reason: modules_apply_presets`). `docs/v2/types/plan-modules.md`
- `AuditLog` — actor, action, object refs, request_id, payload; always written, the `reports.audit` switch only hides the Admin page. **Plain rows** (2026-10-30, `apps/audit/describe.py`): one registry turns every action into kind (money lost / money in / cash & day / menu & stock / staff / settings / sign-ins / orders & KOT), chip label, who + sentence, note, money `{delta, before, after}`, details and a **Needs a look** reason (drawer opened without a sale, refund, removed after KOT, price changed in service, new device); money in text as `{m:<amount>}` tokens for the client's `currency_code`; a test fails on an action missing from the registry. Admin → Audit log shows these rows (no Raw JSON, Kind filter). Superadmin → **Activity** (`GET /ops/activity/`, `apps/audit/ops_views.py`): every shop's log incl. Audit log off, needs-a-look cards, tabs with counts, Technical details. New rows: `auth.login` / `auth.logout` (device, new_device), `order.create`, `order.kot` (`create_order` / `send_to_kitchen` `audit=True` from the views). Types `audit.md`
- Sync stubs — client UUID idempotency contract only

## Middleware

- Tenant resolution: Host subdomain `{slug}.{TENANT_BASE_DOMAIN}` (prefer over header) or `X-Tenant-Slug`. Resolution only — it does NOT authorise; membership is enforced by the DRF permission below.
- Correlation ID (`X-Request-ID`) on request + logs + error responses
- CORS: explicit allowlist only (`CORS_ALLOWED_ORIGINS` + `https://{TENANT_BASE_DOMAIN}` / `https://*.{TENANT_BASE_DOMAIN}` regex, `CORS_EXTRA_ORIGINS` for LAN). Never allow-all. Custom headers allowed: `X-Tenant-Slug`, `X-Branch-Id`, `X-Branch-Code`, `X-Request-ID`, `Authorization`.

## API

- Base path: `/api/v1/`
- Envelope: see `docs/v2/types/api-envelope.md`
- Health: `/health/` and later per-module `/health/<module>/`
- **AuthN:** `apps.core.authentication.ExpiringTokenAuthentication` over per-device `core.AuthToken` (sha256 digest, device label, `last_used_at`, `expires_at` from `AUTH_TOKEN_TTL_DAYS`, default 30; ≤ 20 per user; legacy DRF keys upgrade on first use; mint via `issue_token()`). Logout is per device; `/auth/logout-all/`, `/auth/devices/`, `/staff/<id>/devices/`. The `PrintAgent <token>` scheme is NOT a default authenticator — only `print-jobs/` list, `<id>/ack/`, `agent/heartbeat/` accept it.
- **AuthZ (Phase 0):** default permission `apps.core.permissions.IsTenantMember` (tenant resolved, active real `User`, `user.tenant_id == request.tenant.id`, never the print agent). Views add roles with `tenant_permission(read=Cap.X, write=Cap.Y)`; the role → capability table lives only in `apps/core/roles.py` (contract `docs/v2/types/pos-permissions.md`). Public allowlist = `PUBLIC_ENDPOINTS` (health, auth-login, ops-login, public-shop-resolve, public-enquiry-create). Ops views: `IsPlatformSuperuser`.
- Errors: 401 `not_authenticated`/`authentication_failed`, 400 `tenant_required`, 403 `tenant_mismatch`/`role_forbidden`/`staff_required`/`bill_forbidden`, 429 `throttled`.
- Throttles (`apps/core/throttling.py`, per IP, `MEELMATE_THROTTLE_RATES`): login 10/min, ops login 10/min, public enquiry 5/min. Tests clear the cache per test (`config/test_runner.py`).
- Guard test: `apps/core/tests/test_tenant_isolation.py` sweeps every `/api/v1/` URL (anon, token A + slug B, print agent, ops).

## Logging

JSON structured logs via python-json-logger. Correlation id on every line.

## Config

- No `.env` as primary. `config/local_settings.py` (gitignored) overrides secrets/DB/keys.
- Templates: `local_settings.example.py` (laptop, Postgres `@127.0.0.1`), `local_settings.docker.example.py` (Compose, Postgres `@db`).
- **Postgres only** — no SQLite. Local and production share the same engine.
- `PRODUCTION = True` (local_settings) or `DJANGO_PRODUCTION=1` → HSTS, SSL redirect (except `/health/`), secure cookies, `SECURE_PROXY_SSL_HEADER`, X-Frame DENY; refuses placeholder `SECRET_KEY` / default DB password. Env overrides: `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`. Server template `local_settings.docker.server.example.py` + `docker-compose.prod.yml` + `.env.prod` (see `DOCKER.md` → Production).

## Catalog (Sprint 2 start)

- App: `apps.catalog` — Category, MenuItem, MenuItemVariant
- Types: `docs/v2/types/catalog.md`
- APIs under `/api/v1/catalog/`
- Trial provision seeds **Kerala cafe pack** (tables, menu, stock, cashier/kitchen/waiter)
- CLI: `manage.py seed_kerala_shop --slug <shop>` · Superadmin **Load Kerala demo**
- Admin edit/delete: PATCH + soft DELETE (`is_active=false`) on categories and items
- Category optional image: `POST/DELETE .../categories/<id>/image/` (multipart); `image_url` on list
- Menu item optional image: `POST/DELETE .../items/<id>/image/` (multipart); `image_url` on item payloads
- Kerala/sample seed attaches bundled category PNGs from `apps/core/seed_assets/categories/`
- Variants: POST under item; PATCH/DELETE `/catalog/variants/<id>/`; inactive hidden from lists
- Sizes on the item form (2026-11-01): Admin → Menu → Add / Edit item asks **Price: One price | Sizes**; `variants` on `POST /catalog/items/` (`[{name, price}]`, base price optional = lowest size) and `PATCH /catalog/items/<id>/` (whole list: `{id, price}` keep, `{name, price}` add, left out = removed, same transaction, `catalog.variant.update` audit per change; `services.set_item_sizes`). New size name = dropdown of the shop's size names + **+ New size…** (`sizeNameChoices`, typed names take the list's spelling `withListSpelling`). Web `lib/admin/itemSizes.ts`. Types `catalog.md` § Sizes on the item form
- Modifiers: `ModifierGroup` / `ModifierOption` / `MenuItemModifierGroup` (`modifier_services.py`); `/catalog/modifier-groups/…`, `/modifier-options/<id>/`, `PUT /items/<id>/modifier-groups/`; items carry `modifier_groups` (POS: active, non-empty) + `modifier_group_ids` (every link, admin), prefetched. Types `modifiers.md`
- Availability: `MenuItem.is_available` (false = "Not available" right now, still listed; separate from `is_active` = removed). Bulk `POST /catalog/items/availability/` (`item_ids` | `category_id` | `all`, managers, audited `catalog.item.availability`); `add_order_line` / qty increase refuse it with 400 `item_unavailable`. Admin → Menu switches + bulk bar; POS greys the tile. Types `item-availability.md`
- Promote (2026-10-31): `MenuItemPromotion` (catalog.0014) = one run per dish, on while `stopped_at` null and `ends_at` (next 05:00 shop time) ahead; `POST /catalog/items/<id>/promote/ {promoted}` (owner / manager, audited `catalog.item.promote` / `promote_stop`), `promotion` on every MenuItem payload, `GET /catalog/items/promoted/` (POS 60 s poll), hourly beat `end_expired_promotions` (`promote_end`), removing a dish ends it; POS / app: PROMOTED badge + Promoted chip, manager switch in the hold sheet; Admin → Menu switch + filter; Reports `GET /reporting/promoted/` = plates ordered while promoted per `Order.taken_by`. Types `promote-item.md`
- Media: `MEDIA_ROOT` / `MEDIA_URL=/media/` (local FileSystemStorage; Django `serve()` for `/media/` even when `DEBUG=False` — staging until S3/Caddy)

## Inventory

- App: `apps.inventory` — StockItem, StockMovement, RecipeComponent
- Types: `docs/v2/types/inventory.md`, `docs/v2/types/waste.md`
- APIs under `/api/v1/inventory/`
- `deduct_for_menu_sale()` ready for Billing to call later
- Waste: `GET/POST /inventory/waste/` — categories + cost meta; Admin `/waste`
- Receive: `GET/POST /inventory/receives/` — multi-line purchase; Admin `/receive`; types `stock-receive.md`
- Transfer: `GET/POST /inventory/transfers/` — inter-branch; Admin `/transfer`; types `stock-transfer.md`
- Suppliers: `GET/POST/PATCH/DELETE /inventory/suppliers/` — vendor master; Admin `/suppliers`; types `suppliers.md`
- Purchase orders: `GET/POST /inventory/purchase-orders/` + `.../order/` + `.../cancel/`; receive via `purchase_order_id`; Admin `/purchase-orders`; types `purchase-orders.md`
- `GET /inventory/items/?branch=` — list stock for explicit branch (transfer UI)
- Admin `/inventory` — create stock, adjust, recipes (one row per dish with dish cost + % of price; one form per dish's whole recipe, many ingredient rows, Edit / Delete; `PUT|DELETE /inventory/recipes/<menu_item_id>/`, audited `inventory.recipe.save` / `.delete`, 2026-10-31, `inventory.md` § Recipe per dish), low-stock banner
- `GET /inventory/low-stock/` · `/low-stock/summary/` · `POST .../notify/` (email stub)
- Day report: `low_stock_count` / `low_stock_sample` live snapshot
- Types: `docs/v2/types/low-stock-alerts.md`
- `GET /inventory/movements/` — ledger history in admin

## Billing

- App: `apps.billing` — Invoice, InvoiceLine, Payment (cash/upi/card)
- Types: `docs/v2/types/billing.md`
- Close invoice → inventory deduct; `client_uuid` idempotent create
- Invoice numbers: FY series `2627-0001` (India Apr–Mar, tenant TZ)
- Split pay: many payments per open invoice; `amount_paid` / `amount_due`; close requires due = 0
- Discount / service charge: `POST .../pricing/`; types `docs/v2/types/discounts.md`
- Tax profiles: `TaxProfile` slabs; `docs/v2/types/tax-profile.md`; resolve on bill lines
- No online payment gateway yet (manual UPI record)

## Orders / KDS

- App: `apps.orders` — Order, OrderLine; KDS queue; bill → Invoice (split by seat/lines OK)
- Types: `docs/v2/types/orders.md`, `docs/v2/types/split-bill.md`, `docs/v2/types/void-line.md`
- `table` FK + `table_label` snapshot; `OrderLine.seat` + `OrderLine.invoice` + `void_reason`
- Void: `POST /orders/lines/<id>/void/` `{ reason }` + AuditLog
- Modifiers: `POST /orders/<id>/lines/` `modifier_option_ids` → `OrderLine.modifiers` snapshot, `unit_price` incl. options; bill copies the snapshot price + `modifiers` to `InvoiceLine` (no catalog re-pricing); KDS lines get names, KOT `lines[].modifiers` (agent 0.5.0)
- Table moves: `POST /orders/<id>/move-table/` · `merge/` · `move-lines/` (`orders/table_moves.py`); status `merged` + `merged_into`, `OrderTable` links joined tables (stay occupied, label "T8+T9", released when the order closes); `Order.CLOSED_STATUSES` is the only closed check; fired lines that change table print a `kot_move` slip (agent 0.5.0 only). Types `table-moves.md`
- Item discounts / NC: `POST /orders/lines/<id>/discount/` (percent / fixed / nc on `OrderLine`, copied to `InvoiceLine` via `order_line`, mirrored while the bill is open) and `POST /billing/invoices/<id>/no-charge/` (whole bill → ₹0); `Approval.DISCOUNT` / `NO_CHARGE` bound to line / invoice; bill discount applies on line nets (`tax_engine.compute_bill` `LineInput.discount`). Types `line-discounts.md`
- Kitchen notes: preset `catalog.KitchenNote` (≤ 30 chars, ≤ 40 active, optional category scope) at `/catalog/kitchen-notes/`; line `kitchen_note` normalised + cut at 80 (`orders.services.normalize_kitchen_note`), editable on pending lines via `POST /orders/lines/<id>/note/`; KOT / move slips carry it (agent 0.5.0 prints 80). Types `kitchen-notes.md`
- Packing charge: `MenuItem.packing_charge` (per unit) on parcel orders (`Order.is_parcel`, default takeaway) when `Tenant.packing_charge_enabled`; `POST /orders/<id>/parcel/` (billing rights when an open bill re-prices); snapshot `InvoiceLine.packing_unit_charge`, added to line taxable after discounts/service (`tax_engine` `LineInput.packing`, `billing/packing.py`). Types `packing-charge.md`
- Takeaway tokens: `Order.token_number` per (tenant, branch, business date) from `orders.TokenSequence` (`orders/tokens.py`, locked before the ORD number), wraps at `Tenant.token_max`, `tokens_enabled`; `token_label` hidden once on a table; `GET /orders/?token=N`; on KOT-family, move slips, KDS and receipts (agent 0.5.0). Types `takeaway-tokens.md`
- POS screen switching (web): Counter and the ticket share `lib/pos/menuStore.ts` (menu, categories, `/tenant/settings/`, kitchen notes per sign-in; fresh 60 s), `lib/pos/topSellers.ts` (★ Top sellers on both, kept 5 min) and `lib/pos/unpaidBills.ts` (Unpaid button on both; ticket pick → `/pos/counter?settle=<id>`); the ticket loads order + its bill (or bill preview) in one round via `liveFloor.knownOpenOrder`, full width like Counter, Cash given… on both. Types `quick-bill.md` § Switching screens
- Empty orders: `POST /orders/<id>/drop-empty/` (`orders/empty_orders.py`, order row locked) when the ticket is left with no items (web `leaveBill.dropsOnLeave`): never used (still `open`, no `sent_at`, no print job, no joins / merges) → order deleted, table released, token given back when still today's newest (`give_back_token`), audit `order.drop_empty`; used → `cancel_order` "No items left". `orders.selectors.with_items` keeps item-less orders out of `GET /orders/open/`, cashdesk `open_orders_count` and the day report's `open_orders`; web `openTickets.orderHasItems` out of the strip, Floor takeaways and the Open orders count. Types `quick-bill.md` § Leaving an empty bill
- Staff sales: `Order.taken_by` / `Invoice.taken_by` / `Payment.received_by` (nullable FK → `core.User`, SET_NULL) set from the signed-in member (`core/staff_attribution.acting_staff`); bill from order snapshots the order's taker, a table move onto a free table copies it, replays never change it; `StaffRef {id, username, role}` on Order / Invoice / Payment; `?taken_by=<uuid>|me|none` on `GET /orders/` and bill history. Types `staff-sales.md`
- Quick bill (counter): `POST /orders/quick-sale/` (`orders/quick_sale.py`, one transaction) = `create_order` (`is_parcel` from the body, default false; label "Counter") → `add_order_line` per row → `pay`/`bill`: `send_to_kitchen` only when `orders.kds` or `print_kot_on_send` → `create_invoice_from_order(client_uuid)` → `expected_total` check (409 `total_changed`) → `pay`: `record_payment` key `qs:<client_uuid|invoice id>` + `close_invoice` (same audits / drawer kick as the separate calls); `bill`: pre-bill via `printjobs.enqueue_pre_bill_if_enabled` (order-linked, `invoice_id` null, never the original); `hold`: order + lines. `GET /billing/invoices/unpaid/` (`billing.selectors.list_unpaid_invoices`, branch-scoped, oldest first, cap 100) and `POST /billing/invoices/<id>/settle/` (pay due + close, key `settle:<id>`). Pre-bill marker `Invoice.pre_bill_printed_at` / `pre_bill_total` (`billing.services.mark_pre_bill_printed`: the print app's `printed` ack of a pre-bill job — `printjobs.services.mark_pre_bill_from_job`, payload `invoice_id`, never at queue time — or `receipt/print/` on an open bill; a pre-bill on its way needs the discard PIN, `pre_bill_on_its_way`; ticket `lib/pos/preBillSlip.ts` shows sending / printed / not printed); `Invoice.pay_later` (quick sale `bill` only; migration 0013 backfills open ones): discard needs the PIN printed or not, and the ticket never discards it on leave (`leaveBill.discardsOnLeave`); `close_invoice` skips the BILL job per `Tenant.paid_bill_print` (`always` · `skip_after_pre_bill`: same pre-bill total · `on_request`: never; `billing.services.skip_bill_print_at_close`) → `invoice.bill_print_skipped` → `meta.bill_print_skipped` on close / settle / quick-sale. Print on request: `POST /billing/invoices/<id>/print/` (`billing.controls.print_bill_on_request`: pre-bill for an open bill, the ORIGINAL once for a closed one; 409 `no_bill_printer` / `already_printed`). `POST /orders/<id>/quick-add/`: new lines on the order's one open bill (add-on KOT, recalc, optional updated pre-bill). `POST /orders/<id>/quick-remove/` (`orders/quick_remove.py`): rows off the one open bill — a whole row deletes the bill line and voids the order line (reason, no bill), part of one lowers both; recalc, CANCEL KOT for fired rows (removed qty), optional updated pre-bill, `Approval.REMOVE_BILL_ITEMS` bound to the bill + removed value, checked last (403 rolls back); audit `invoice.remove_items`. `POST /orders/<id>/quick-edit/` (`orders/quick_edit.py`, 2026-10-30): quick-add rows then quick-remove rows in one transaction, one pre-bill; the Counter's **Edit items** mode (editable bill rows on the slip, reason + manager PIN box under it, `lib/pos/removeItems.ts`) uses only this one. Types `quick-bill.md`. `Order.is_quick_bill` (set by `create_order(is_quick_bill=True)` from the quick sale) marks the order's origin. Every bill prints the compact layout: receipt `layout: "compact"` + `at_table` (`billing/receipt.py`, `receipt.md` § Compact bill; agent 0.9.0 `render.build_bill`, `ReceiptView`). Paper width: `PrintAgent.paper_mm` (superadmin printer map; agent 0.8.0 takes it from the heartbeat) and shop fallback `Tenant.receipt_paper_mm`; receipt `paper_mm` via `printjobs.services.bill_paper_mm`
- Open orders screen: `GET /orders/open/` (`orders.selectors.open_orders_without_bill`: active, no `Order.invoice`, no non-void line on a bill; branch-scoped, newest first, cap 100) with `bill_preview` per order (`orders/open_orders.bill_previews`: unsaved `billing.services.new_invoice` / `new_invoice_line` from `orders.services.order_bill_fields` / `order_line_bill_fields`, priced by `billing.legal.price_invoice` → pure `billing/pricing.price_bill`, the same path `recalculate_invoice` → `legal.apply_tax` runs; fixed queries, no writes). `POST /orders/<id>/checkout/` (`run_checkout`, one transaction): lock order → 409 `already_billed` → fire unsent lines when `kitchen_in_use` → `create_invoice_from_order` → `expected_total` (409 `total_changed`) → `bill`: `print_pre_bill` / `pay`: `quick_sale.pay_and_close` key `checkout:<invoice id>`. Types `quick-bill.md` § Open orders screen

## Tables

- App: `apps.tables` — Table, Reservation; floor snapshot
- Types: `docs/v2/types/tables.md`, `docs/v2/types/reservations.md`
- Admin `/reservations` — book + seated/cancel/no-show; soft capacity warn; hold 1 h before → 15 min after
- POS: reserved tile blocked until Seated / grace end; today’s bookings strip
- Occupy on order create refuses active booked hold; free (or re-reserve) when idle
- Admin edit/soft-delete; refuse remove while open ticket

## POS / KDS / shop admin / superadmin

- Package: **`web/`** — one Next.js app, Docker service `web` on **:3000**
- Shop: `/pos` · `/kds` · `/admin`
- MeelMate: `/superadmin`
- Types: `docs/v2/types/shop-admin.md`, `docs/v2/types/ops-admin.md`, `docs/v2/types/pos.md`, `docs/v2/types/kds.md`

## POS (staff client)

- Routes under `/pos` (login · floor · ticket)
- Auth: `POST /api/v1/auth/login/` → DRF Token; `POST /auth/password/` self-serve change
- Screens: login · floor · ticket (category rail + search + tap tiles / qty sheet / seat / send-kitchen / split bill / split pay / close)
- Login UI shares Admin green split-panel theme (`AdminLoginLayout` / `login-shell.css`)
- Ticket route: `/pos/ticket/[orderId]`; legacy `/pos/table/...` redirects
- Takeaway: floor **New takeaway** + active no-table strip (`docs/v2/types/takeaway.md`)
- Variant + quantity sheet on ticket Add — multi-size: **qty per variant**; plain items: shared qty chips
- Ticket lines: **− / +** qty on unbilled lines (`POST .../lines/<id>/quantity/`)
- Demo seed: `manage.py bootstrap_pos_demo` → democafe / owner@democafe.test / pass12345
- Slice 2: cash|upi|card pay, cancel ticket, fire-new pending lines
- **Mobile:** sibling `meelmate-app/` — bare React Native (no Expo); Phases 1–5: login, floor, ticket, receipt, discount/SC (`docs/v2/types/pos-mobile.md`)
- Shop setting `waiters_can_bill` (default on) — Admin → Staff; see `pos-permissions.md`

## Shop admin

- Routes under `/admin` — tables + menu + onboarding (`onboarding.md`)
- Tables create + edit + block/unblock; catalog + variants + inventory + staff
- Branches `/admin/branches`; Inventory, Staff, Reports
- API: `GET/POST /api/v1/onboarding/` (+ dismiss/restore)

## Superadmin

- `/superadmin/login` + `/superadmin` — create 14-day trials + owner credentials (`ops-admin.md`)
- Superadmin: **Load Kerala demo** / **Clear Kerala demo** per shop; CLI `seed_kerala_shop --slug …` / `--clear` (Clear keeps recipe links on the hidden items; demo staff signed out)
- **Clear data** (`apps/core/shop_data_clear.py`, `GET|POST /ops/tenants/<id>/clear-data/`, `…/<clear_id>/restore/`): tick menu · add-ons · kitchen notes · tables · stock · suppliers · staff · branches · tax rates → rows set `is_active=false` (never deleted; owner, default branch, default / in-use tax rate kept; tables refused while a table ticket is open; stock's recipe links set aside). `ShopDataClear` keeps ids, released quick codes and recipe links, so each clear restores once; audited `tenant.data.clear` / `tenant.data.restore`. Web `OpsShopClearData` on Shop details (`ops-admin.md` § Clear shop data)
- **Reset for go-live** (`apps/core/shop_reset.py`, `GET|POST /ops/tenants/<id>/reset/`): trial shops only, shop code typed. Deletes for good the test activity (bills, orders, credit notes, cash desk, stock movements / POs / receipts / transfers, reservations, clock-ins and punches, print jobs, offline sync rows), optionally every staff login except owners and MeelMate staff; bill numbers back to 1 (`DocumentSequence` rows kept, so branch series stay), stock quantities 0, busy tables free, and the shop's audit log cleared except `tenant.reset` rows (2026-10-30; one-off `manage.py clear_log_before_reset <slug> [--yes]` for shops reset earlier). Menu, tax rates, tables, printers + print-app token and settings stay. Every shop model sits in `WIPED` or `KEPT` (test fails for a new one). Audited `tenant.reset`. Web `OpsShopReset` between Clear data and Delete shop (`ops-admin.md` § Reset a shop for go-live)
- Status (trial / active / expired / suspended) on the shop page; a change is audited `tenant.status.update`. **Delete shop** (`apps/core/shop_delete.py`, `DELETE /ops/tenants/<id>/`): suspended shops that never issued a bill, shop code typed to confirm, audited `tenant.delete`; shop rows carry `delete_blocked` (`ops-admin.md` § Delete a shop)

## KDS

- Routes under `/kds` — kitchen tickets, poll, bump preparing→ready→served

## Reporting

- App: `apps.reporting` — `GET /api/v1/reporting/day/` (`?date=` or `?from=&to=` + `?branch=all|<id|code>`)
- Reporting 2026-10-25: DayReport adds `avg_bill`, `by_hour` (24 rows, `ExtractHour` in the shop tz), `slow_items` (active items, fewest sold), `compare` (same-length period before); `GET /reporting/item-profit/` (`reporting/item_profit.py`: per item + size, revenue = Σ `taxable_value`, unit cost = recipe × `MenuItemVariant.recipe_share` × `StockItem.cost_per_unit`, today's recipe; `inventory.selectors.recipe_cost_components`). Catalog: `MenuItem.short_code` (unique per shop when set), `GET /catalog/items/top/` (`billing.selectors.top_sold_menu_items`). Stock deduction, restock and the oversell gate use `recipe_share`.
- Reporting 2026-10-30: DayReport adds `top_items_by_revenue` (top 10 by money; `top_items` and it come from one grouped query), `items_sold` {quantity, revenue} and `unsold_items_count` (both from the slow-items queries). Admin → Reports: fact cards (Star dish · Many plates, little money · Not selling), best sellers by money as bars, slow items as chips, Staff as one card per person + Money check (`ReportInsights.ItemInsights`, `StaffSalesPanel`). Types `reporting.md` § UI.
- Types: `docs/v2/types/reporting.md` (v2: branch scope, tips, voids, shifts)
- Scope explicit via `branch=` — does **not** use `X-Branch-Id`
- Staff sales: `GET /reporting/staff/` (`Cap.REPORTING_READ`, day-report params; rows per person + "not recorded", totals reconcile with `day/`) and `GET /reporting/staff/me/` (`Cap.ORDERS_READ`, today, own row) — `reporting/staff_sales.py`, grouped aggregates only. Types `staff-sales.md`
- Orders history 2026-10-31: `GET /reporting/orders/` (`reporting/orders_history.py`, `Cap.REPORTING_READ`, module `billing.pos`, day-report period by order `created_at`, `state` / `kind` / `taken_by` filters, limit 60 / max 200): one SQL `CASE` gives each order's state (cancelled / paid = billed / unpaid = active with an open bill / open) for the filter, `meta.counts` and the rows; `meta.summary` paid total, average bill, median time to pay (`PERCENTILE_CONT`), median kitchen send; per row items (6), total, due, payments per method, bill to open, minutes to paid, longest kitchen send + slow flag (service-speed rules shared: `cooked_line_rows` / `kitchen_sends` / `within_normal`), discount, void lines, reprints. 10 queries whatever the count. Admin `/admin/orders` (sidebar **Orders**): tabs All orders (cards, Today first) · Open now (old Open orders table; `/admin/open-orders` forwards); a card opens `/admin/bills?bill=<id>` (`BillHistory initialBillId`). Types `reporting.md` § Orders history
- Admin UI `/reports` — branch picker, from/to, presets, tips/voids/shifts panels, CSV

## Receipt preview

- Types: `docs/v2/types/receipt.md`
- `GET /api/v1/billing/invoices/<id>/receipt/`
- POS `/receipt/[invoiceId]` — monospace slip layout + **Print** (`window.print`) + Back to floor
- **Bill looks** (`receipt.md` § Bill looks): Classic / Khamang per shop (`Tenant.bill_look`, superadmin `ops_bill_look.py`, switches `bill_brand_line`, `bill_upi_qr`, `bill_waiter_name`). Bill line names use the size short name (`MenuItemVariant.short_name`, blank → first letter; `billing.receipt.bill_line_name`, bills only, KOT keeps the full name); `waiter_name` = the waiter who took the order, capitalised login name (`bill_waiter_name`). Agent 1.2.3 / `ReceiptView`: Item | Qty | Rate | Amount heading on every bill (58 mm too since agent 1.2.5, 2026-10-31; qty on the item's row), total labelled BILL AMOUNT, WAITER row
- **Print agent USB:** `print-agent/` polls jobs → ESC/POS Food Chow `0456:0808` (see `print-agent.md`)
- **Print agent Bluetooth:** `--transport bluetooth` + SPP `/dev/cu.BlueToothPrinter` (macOS); `--test-page` for local ink check
- **Mac app (agent 0.6.0):** `MeelMate Print.app` menu bar (DMG from `print-agent/macos/build.sh`, code in `print-agent/core/`): connect with the shop token, pick a paired Bluetooth printer (`rfcomm`), test page, starts at login; agent checks the printer and heartbeats `printer_status` online/offline/unknown

## Offline (POS)

- Types: `docs/v2/types/offline.md`
- Dexie cache (menu/floor) + outbox flush; `client_uuid` on order.create
- Banner: Offline / queued / Sync now + **Queue** panel (retry/dismiss errors)
- Harden: pending table tile; one create per table; **ReadyTicket** survives leave-floor
- Open ticket after sync: ReadyTicket + event → `/ticket/<id>`
- Pay/close queue when invoice already open; bill-create offline via provisional invoice + `client_uuid`

## Staff

- Types: `docs/v2/types/staff.md`, `docs/v2/types/staff-shifts.md`
- `GET/POST /api/v1/staff/`, `POST .../active/`, `POST .../password/`
- Shifts: `POST /shifts/clock-in|clock-out/`, `GET /shifts/me/`, `GET /shifts/`
- Attendance report (2026-10-27): `GET /shifts/report/?from&to[&user][&branch][&export=daily|summary]` — owner/manager, ≤ 31 dates, shift counted on its shop-local clock-in date, both sources (POS + fingerprint); CSV with BOM + injection escaping. Code `apps/core/shift_report.py` (pure) + `AttendanceReportView`. `AUTO_CLOSE_NOTE` lives in `shift_services` (biometric imports it)
- Attendance day view = report v2 (2026-10-27): `?date=` shortcut; every date per staff with `status` (still_in / half_day / present / absent / not_in / upcoming / not_joined), working / break / total, punches (auto-closed → only the in; `next_day` outs), late / early vs shift times with grace (night shift ends next day); owners listed only with a shift or device ID; `today`, `rules`, new totals; new daily / summary CSV columns. Rules come from the biometric app via `load_rules` (`apps.get_model`, `.filter().first()`, none while `hr.biometric` is off)
- Admin `/staff` · `/shifts`; POS floor + Account clock in/out
- Self-serve: `POST /api/v1/auth/password/` + Account screens (admin / POS / KDS)
- Types: `docs/v2/types/auth.md`
- `User.biometric_ref` = the staff member's device user ID, unique per shop (see Biometric attendance)

## Biometric attendance

- Types: `docs/v2/types/biometric.md` · app `apps/biometric/` · feature `hr.biometric` · owner/manager only
- Settings in three layers: `DeviceProfile` (global: driver + protocol data — handshake lines, command templates, timings) ← `AttendanceDevice.overrides`; shop rules `AttendanceSettings` (double tap 120 s, max shift 16 h). Each driver has `validate_settings(obj) -> list[str]` (allowed keys / types / ranges, ≤ 8 KB) used by the ops API and the Django admin forms
- Driver `zk_adms` (eSSL / ZKTeco push): `/iclock/cdata|getrequest|devicecmd`, plain HTTP via `deploy/iclock.caddy`, exempt from the SSL redirect, `iclock` throttle 240/min per IP. Unknown serial → `pending` device + 403 until a shop claims it
- Punch → `AttendanceEvent` (unique serial + device ID + time) → toggle rule → `StaffShift(source=biometric)`; statuses applied / unlinked / duplicate / out_of_order / history / rejected; setting a staff device ID replays that ID's unlinked punches
- Commands `check` `info` `reboot` `query_users` `push_user` `fetch_logs`: one per poll, re-sent after 120 s, expire after 3 sends, acks matched by id + device
- Shop API `/api/v1/biometric/` devices · commands · users · settings · staff · events; Admin `/admin/attendance`
- Staff consent (DPDP, 2026-10-27): `StaffBiometricConsent` (1 row per staff, `withdrawn_at`); `PUT staff/<id>/` needs active consent or `consent: true` for an ID (400 `consent_required`), `consent: false` with an empty ID withdraws; staff rows carry `consent_at`. Punch processing never reads consent (legacy linked staff keep punching). Audit `biometric.staff_consent`
- Ops API (2026-10-27) `/api/v1/ops/biometric/` (superuser): all devices (pending first, `punches_7d`, `feature_on`), PATCH claim / release / branch / profile / overrides / status in one locked transaction (409 `release_first` across shops), delete pending junk, request log, commands, profiles CRUD with default flip; audited `ops.biometric.*`. Code `ops_views.py` / `ops_urls.py`
- `manage.py biometric_simulate --base-url --serial [--users] [--punch ID[@time]]` = a fake eSSL device over HTTP (urllib; dry run for non-local hosts unless `--yes`)
- Work hours (2026-10-27, migration 0004): `AttendanceSettings.work_start/work_end/late_grace_minutes/half_day_minutes` + `StaffWorkHours` (per-staff override); `settings/` PATCH and `PUT staff/<id>/hours/` (both or neither, not equal, both null deletes); staff rows carry `work_start/work_end`; audit `biometric.staff_hours`. Read only by the attendance report, never by punch processing
- Never stores fingerprint / face templates (dropped; redacted from the 7-day `DeviceRequestLog`)

## Expenses book (2026-11-15)

- Types: `docs/v2/types/expenses.md` · app `apps/expenses/` · feature `expenses.book` (area Business, needs POS billing, only in the Everything preset, off for every existing shop)
- Models: `ExpenseType` (shop's own list, Malayalam name, one `is_salary` type; defaults Chicken … Gas + Salary seeded once), `Expense` (V-0001 via `core.RunningNumber` key `V`, branch, type snapshot, amount + `currency_code`, cash / upi, paid to, note, salary staff + `salary_month`, active / cancelled with reason, `cash_session`, `client_uuid`), `StaffSalary` (monthly amount per staff), `ExpenseSettings` (`voucher_print` superadmin switch, `types_seeded`)
- Caps `expenses.write` (owner, manager, cashier; waiter while `waiters_can_bill`), `expenses.manage` (owner, manager), `expenses.salary` (owner only). Without manage: request branch + today / yesterday, cancel own while its till is open. Salary hidden from everyone without the salary cap (lists, totals, report, day report, audit log)
- API `/api/v1/expenses/` settings · types · list / create (idempotent by `client_uuid` and `Idempotency-Key`) · detail · cancel · voucher · print · paid-to · report (+ CSV) · salary-sheet; ops `GET|PATCH /ops/tenants/<id>/expenses/` (`expense_voucher_print`, audited `tenant.settings.update`)
- Day close: cash entries link to the branch's open till (row locked); `cashdesk.services.expected_cash` subtracts `expenses_cash` (own line); X / Z carry `expenses` + `expense_rows`; the Z print job folds them into pay-outs for print apps ≤ 1.2.7 (`printjobs.services.z_paper_payload`)
- Voucher slip: print job kind `expense_voucher`, created only when a bill-printer app reports ≥ 1.2.8 (`EXPENSE_VOUCHER_AGENT_VERSION`), else the create answer says `browser` and the web prints the `voucher` payload. Print app 1.2.8 renderer = follow-up
- Report: totals by type / paid to / method / day, cancelled, Sales (`reporting.services.net_sales_for_range` = Reports' net sales) − Expenses = Left; day report `expenses` block while the switch is on
- Audit `expense.create` · `expense.cancel` · `expense_type.create|update` · `staff.salary_set` (describe.py)
- Web: Admin › Expenses `/admin/expenses` (Book / Report / Salary sheet by `permissions`), POS › Expenses `/pos/expenses` (name menu + Day; offline outbox kind `expense.create`), browser voucher print (`VoucherSlip`, 80 mm), Day close "Expenses (cash)" line + rows (`DayReportView`), Reports Expenses card, Superadmin → shop → Printers "Print expense vouchers" (`lib/expenses.ts`, `components/expenses/`)

## Print jobs (queue only)

- App: `apps.printjobs` — enqueue on bill close / kitchen send
- Types: `docs/v2/types/print-jobs.md`, `docs/v2/types/print-agent.md`
- API: `GET /print-jobs/` (staff `?order=<uuid>` for the POS KOT strip), ack, retry, `GET` settings / agents / stations; agent heartbeat (returns `shop`; `printer_status` normalised; agents list has computed `printer_online` / `printer_error`, `routing` all / stations / none, `prints_nothing`)
- **Printer map (superadmin only, 2026-10-18):** `apps/printjobs/printer_map.py` — `GET|PUT /ops/tenants/<id>/printer-map/` (printer → Bills / Cash drawer / KOT / KOT sections; whole-map PUT splits combined receipt+kitchen stations, creates Bills / Kitchen on demand, assigns, sets `BranchPrintSettings.routing_managed` + drawer, derives `print_bill_on_close` / `print_kot_on_send`, audited `print.map.update`), `POST|PATCH|DELETE /ops/tenants/<id>/kot-sections/` (station + `Category.print_station` membership), `DELETE /ops/tenants/<id>/print-agents/<id>/` (offline only). **Managed routing:** no job for a slip whose station has no printer; `PrintAgent.prints_nothing` claims nothing; new print apps in a managed shop start `prints_nothing`. Shop writes (`PATCH|DELETE agents/<id>/`, `POST|PATCH|DELETE stations/`, `PATCH settings/`) → 403 `managed_by_support`; catalog `print_station` read-only
- **Supplier printer (2026-11-02):** printer map tick `supplier` (not exclusive, several per branch) → its own `PrintStation.is_supplier` (`Supplier`, `Supplier 2`; created / kept / deleted by the map save, pending slips cancelled on removal; never a section or menu-code target). `enqueue_kot_jobs` / `enqueue_kot_move_jobs` add one slip per supplier station with a printer (`supplier_stations`) with every line of the send, `supplier: true`, header `Supplier` / `Supplier - new items` (add-on) — plain KOT, no print app update. `print_kot_on_send` counts it. **Tables** (slice 2): `supplier_all_tables` / `supplier_tables` (M2M) / `supplier_takeaway` (printjobs.0011); `supplier_stations(sides=[order_sides(order)])` keeps stations that take the order's tables (primary + merged) or, with no table, takeaway; move slips also reach the old side (`from_table_ids` from `move_order_table` / `move_lines`); map GET `tables` + row `supplier_tables` (null = all) / `supplier_takeaway`, audit tick `supplier:T3,T4,takeaway`; Superadmin card: Supplier tables All / Pick + table chips + Takeaway & counter, warning "No supplier slip for …". **Shop choices** (slice 3): `BranchPrintSettings.supplier_addon` new_items | full_order, `supplier_cancel` small | full_order (printjobs.0012, same on every branch, map GET/PUT top level, audited with `_before`); full-order slips = every fired line (`_full_order_rows`), add-on lines `(NEW)`, cancel lines crossed, `kot_type: new`, header `Supplier - full order`, nothing left → small cancel slip; Superadmin "Supplier slips" box (two selects) while any printer has Supplier; print app Total Qty skips crossed rows (next build). Types `print-jobs.md` § Supplier printer
- **KOT sections pick single items (2026-11-02):** `POST|PATCH …/kot-sections/` `item_ids` → `catalog.services.set_print_station_items` (item in one section, moves on tick, unlisted active items back to ""); item code wins over its category's (router unchanged); delete clears items too; map `sections[].item_ids` + `items` (active, menu order); Superadmin section drawer: Single items search + ticks, list row `Beverages + Dosa`, card hint `Only Beverages + Dosa`. Types `print-jobs.md` § KOT sections
- POS: `PrinterStatusPill` (floor + ticket: Printer online / offline / not checked / Print app offline) and `KotPrintStatus` strip (KOT n · Station — Sent / Printing / Printed ✓ / Not printed + Retry); Admin topbar badge uses the same `printerPillState`
- Timeout: `Tenant.print_job_timeout_seconds` (default 15) — stale jobs fail; agent only gets fresh pending
- What prints: `Tenant.print_bill_on_close` / `print_kot_on_send` (both default on), derived from the superadmin printer map since 2026-10-18 (shop PATCH locked). KOTs off = bills-only counter; POS pill follows either switch, KOT strip only KOTs
- Auth: shop `Tenant.print_agent_token` via `Authorization: PrintAgent …`
- Ops: shop rows carry `print_agents_summary`; `GET /ops/tenants/<id>/print-agents/`; Superadmin → Printer cards + shop **Printers** tab (Turn on Printers when off)
- Copies: `Tenant.print_copies` (superadmin, `GET|PATCH /ops/tenants/<id>/print-copies/`, 1–3 per bill / kot / credit_note / z_report); enqueue adds `copies` to originals only (`with_copies`); agent 0.7.0 prints them, bill copies labelled ORIGINAL FOR RECIPIENT / DUPLICATE FOR SUPPLIER
- Agent: `print-agent/` (USB / Bluetooth / network ESC/POS; heartbeat)

## Software-first

- Roadmap: `docs/v2/brain/SOFTWARE_FIRST.md` — no printer/biometric blockers

## Phase 1 modules (2026-10-14)

- **Shop legal profile** — Tenant/Branch GSTIN, FSSAI, regime, state, address, UPI; `GET/PATCH /tenant/settings/`; `apps/core/gst.py`, `shop_profile.py`; Admin `/admin/shop-profile`; types `shop-profile.md`
- **GST engine** — `apps/billing/tax_engine.py` + `legal.py` (apply_tax, freeze_at_close, buyer details `POST /billing/invoices/<id>/buyer/`); receipt contract `receipt.md`; web `ReceiptView`, `BillSummary`, in-house QR
- **Fiscal** — `apps/fiscal`: DocumentSequence (gapless, at close), CreditNote (+lines, reprint); `/billing/credit-notes/…`; types `invoice-numbering.md`, `credit-notes.md`; bill history `/pos/bills`, `/admin/bills`
- **Manager approval** — `apps/core/approvals.py`, `/auth/manager-approval/`, `/auth/manager-pin/`; web `ManagerPinDialog`, `withManagerApproval`; types `manager-approval.md`; shop setting `Tenant.manager_pin_required` (one switch, superadmin only since 2026-10-30: `/ops/tenants/<id>/manager-pin/`, Superadmin → shop → Manager PIN tab `OpsManagerPin`; `Approval.pin_required` honoured inside `consume_manager_approval`; `manager_pin_skip` column ignored); the 403 names the action (`error.details.action`, `approvalForRetry`); printed bill: discard → `DISCARD_INVOICE`, lower service charge → `SERVICE_CHARGE_REMOVE`; leaving a ticket never asks (`discardsOnLeave`: a draft bill is discarded, a printed / part-paid / edited one stays open)
- **Audit** — `audit_request` helper; `GET /audit/logs/`; Admin `/admin/audit`; types `audit.md`
- **Cashdesk** — `apps/cashdesk`: CashSession, CashMovement, Z reports; `/cashdesk/…`; POS `/pos/day`, Admin `/admin/day-close`; types `day-close.md`
- **Handoff** — `apps/core/handoff.py`, `/auth/handoff/` + `/redeem/`; web `lib/handoff.ts`

## Phase 2 modules (2026-10-17)

- **Replay-safe mutations** — `apps/sync/idempotency.py` `@idempotent` (below `@api_view`): `Idempotency-Key` header → `IdempotencyRecord` stored with the mutation, 2xx replayed (`meta.replayed`), mismatch → 409 `idempotency_conflict`. On orders/billing POS mutations; payments keep their own key. Types `offline.md`
- **Outbox** — `web/src/lib/pos/offline/` `scopes.ts` (per order/invoice/table dependency chains), `failure.ts` (retry vs staff-action classes, backoff 10 s→5 min); replays send `Idempotency-Key` + `X-Offline-Replay: 1`
- **Tenant lifecycle** — `apps/core/lifecycle.py` inside the default permission: 403 `tenant_suspended`, read-only 403 `subscription_expired` with an allowlist; `auth/me.access`. Types `tenant-lifecycle.md`
- **Pagination** — `apps/core/pagination.py`: opt-in `?limit=&offset=` (≤ 200) → `meta.pagination`; capped histories. Types `api-envelope.md`
- **Celery beat** — `config/celery.py`: `expire_trials` (hourly), token + idempotency purge (daily), `low_stock_digest` (hourly, per-shop local hour)
- **Upload validation** — `apps/catalog/uploads.py` (Pillow-verified JPEG/PNG/WebP, size + pixel caps)
- **Print stations & drawer** — `PrintStation` per branch; `print_station` code on Category/MenuItem; KOT split per station; poll claims jobs (`SKIP LOCKED`); `drawer_kick` job (auto on live cash payment, manual no-sale with `Approval.OPEN_DRAWER`); print agent 0.4.0. Types `print-jobs.md`, `print-agent.md`
- **KDS** — forward-only bumps (manager one-step recall, audited `order.line.recall`); Web Audio chime + mute; visibility-aware polling (`lib/ui/usePolling.ts`)
- **POS UX** — 48px targets, in-app dialogs (`lib/ui/useConfirmDialog.tsx`, no `window.confirm`), shortcuts (`lib/ui/shortcuts.ts`), ≤ 860px dock / ≤ 480px phone layout. Types `pos.md`, `kds.md`
- **PWA** — `app/manifest.ts`, hand-written `public/sw.js` (shell + static only, never API), update toast; error/not-found pages per surface; optional Sentry (`lib/monitoring/`). Types `pwa.md`
- **Ops** — `/health/` (live) + `/health/ready/` (DB, Redis, migrations); backups/restore drill; worker + beat services. Runbook `docs/v2/OPS.md`

