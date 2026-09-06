# MeelMate ERP V2 Core (living)

## Models (Sprint 1)

- `Tenant` — status (trial/active/expired), plan, timezone, currency_code, trial_ends_at
- `TenantAwareModel` — abstract; `tenant` FK + scoped manager
- `User` — custom user; belongs to tenant; role; `username` = `{slug}__{email}` (Django USERNAME_FIELD)
- `Plan` / `PlanFeature` — feature keys enabled per plan
- `AuditLog` stub — actor, action, object refs, request_id
- Sync stubs — client UUID idempotency contract only

## Middleware

- Tenant resolution (subdomain / header for now)
- Correlation ID (`X-Request-ID`) on request + logs + error responses

## API

- Base path: `/api/v1/`
- Envelope: see `docs/v2/types/api-envelope.md`
- Health: `/health/` and later per-module `/health/<module>/`

## Logging

JSON structured logs via python-json-logger. Correlation id on every line.

## Config

- No `.env` as primary. `config/local_settings.py` (gitignored) overrides secrets/DB/keys.
- Templates: `local_settings.example.py` (laptop, Postgres `@127.0.0.1`), `local_settings.docker.example.py` (Compose, Postgres `@db`).
- **Postgres only** — no SQLite. Local and production share the same engine.

## Catalog (Sprint 2 start)

- App: `apps.catalog` — Category, MenuItem, MenuItemVariant
- Types: `docs/v2/types/catalog.md`
- APIs under `/api/v1/catalog/`
- Trial provision seeds sample Starters/Mains menu

## Inventory

- App: `apps.inventory` — StockItem, StockMovement, RecipeComponent
- Types: `docs/v2/types/inventory.md`
- APIs under `/api/v1/inventory/`
- `deduct_for_menu_sale()` ready for Billing to call later
- Admin `/inventory` — create stock, adjust (receive/adjust/waste), recipe links, low-stock banner

## Billing

- App: `apps.billing` — Invoice, InvoiceLine, Payment (cash/upi/card)
- Types: `docs/v2/types/billing.md`
- Close invoice → inventory deduct; `client_uuid` idempotent create
- No online payment gateway yet (manual UPI record)

## Orders / KDS

- App: `apps.orders` — Order, OrderLine; KDS queue; bill → Invoice
- Types: `docs/v2/types/orders.md`
- `table` FK + `table_label` snapshot

## Tables

- App: `apps.tables` — Table, Reservation; floor snapshot
- Types: `docs/v2/types/tables.md`
- Occupy on order create; free when last active order billed

## POS (staff client)

- Package: `pos/` — Next.js App Router
- Types: `docs/v2/types/pos.md`
- Auth: `POST /api/v1/auth/login/` → DRF Token
- Screens: login · floor · ticket (add / send-kitchen / bill+cash close)
- Demo seed: `manage.py bootstrap_pos_demo` → democafe / owner@democafe.test / pass12345
- Slice 2: cash|upi|card pay, cancel ticket, fire-new pending lines

## Shop admin

- Package: `admin/` — Next.js on port **3001**
- Types: `docs/v2/types/shop-admin.md`
- Tables create + block/unblock; catalog categories + items create
- Inventory, Staff, Day report screens

## KDS

- Package: `kds/` — Next.js on port **3002**
- Types: `docs/v2/types/kds.md`
- Board polls `/orders/kds/`; bump line preparing → ready → served

## Reporting

- App: `apps.reporting` — `GET /api/v1/reporting/day/`
- Types: `docs/v2/types/reporting.md`
- Admin UI `/reports` — closed sales, pay mix, top items, open floor counts

## Receipt preview

- Types: `docs/v2/types/receipt.md`
- `GET /api/v1/billing/invoices/<id>/receipt/`
- POS `/receipt/[invoiceId]` — browser print stand-in for thermal

## Offline (POS)

- Types: `docs/v2/types/offline.md`
- Dexie cache (menu/floor) + outbox flush; `client_uuid` on order.create
- Banner: Offline / queued / Sync now
- Harden: pending table tile; one create per table (no double-tap queue)

## Staff

- Types: `docs/v2/types/staff.md`
- `GET/POST /api/v1/staff/`, `POST .../active/`
- Admin `/staff` — create waiter/kitchen/cashier/manager; deactivate
