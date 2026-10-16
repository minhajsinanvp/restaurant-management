# Low-stock alerts — MeelMate ERP V2

Surface items where `qty_on_hand <= reorder_level` so owners restock before 86s.

Feature key: `inventory.stock` (same as inventory; no separate gate yet)

Depends on: Inventory `StockItem` (`docs/v2/types/inventory.md`)

## Rule

Active stock only. Low when:

```
qty_on_hand <= reorder_level
```

Branch-scoped via `X-Branch-Id` / `X-Branch-Code` on inventory endpoints. Day report uses explicit `?branch=` (same as other live snapshots).

## LowStockAlertSummary

```
LowStockAlertItem {
  id: UUID
  name: string
  sku: string
  unit: string
  qty_on_hand: Decimal
  reorder_level: Decimal
  branch_id: UUID | null
}

LowStockAlertSummary {
  count: int
  items: LowStockAlertItem[]   # up to 20, name asc
  sample_names: string[]       # first 5 names for banners
}
```

## API

- `GET /api/v1/inventory/low-stock/` — full list (existing; StockItem serializer)
- `GET /api/v1/inventory/low-stock/summary/` — `LowStockAlertSummary` for banners
- `POST /api/v1/inventory/low-stock/notify/` — **email stub** (owner/manager)
  - Builds subject/body from summary; **logs only** (no SMTP provider yet; the daily digest below reuses it)
  - Returns `{ queued: false, channel: "log", count, sample_names, subject, body_preview }`

## Daily digest (background job)

`apps.inventory.tasks.low_stock_digest` — Celery beat, **hourly** (`config/celery.py`). For each
shop it fires once per local day at `LOW_STOCK_DIGEST_LOCAL_HOUR` (settings, default **8**, in
`Tenant.timezone`):

- Shops: `status` gives full access (`active`, or `trial` before `trial_ends_at`; never
  expired/suspended) **and** `inventory.stock` is enabled (`PlanFeature`).
- Scope: one digest per **active branch** (`low_stock_summary(tenant, branch=…)`); a shop with
  no active branch gets one shop-wide digest.
- Skips a scope with `count == 0`.
- Delivery: the same log-only stub as `notify/` (`notify_low_stock_stub`) — no email/SMS
  provider yet.
- Persistence + idempotency: one `AuditLog` per (shop, branch, local date) with
  `action="inventory.low_stock.digest"`, `object_type="branch"` (or `"tenant"`), `actor=null`,
  payload `{date, branch_id, count, sample_names, channel: "log", queued: false}`. A rerun on the
  same local date finds the row and skips, so retries never double-notify. Owners see the digest
  in the audit log viewer.
- `low_stock_digest(force=True)` ignores the local-hour gate (manual runs / tests); the per-day
  idempotency still applies.

## Day report (live snapshot)

`GET /api/v1/reporting/day/` adds:

```
low_stock_count: int           # now, scoped by report branch=
low_stock_sample: string[]     # up to 5 names
```

Not historical — same pattern as `open_orders` / `occupied_tables`.

## Admin UI

- **Global banner** in Admin shell when `count > 0` — link to `/inventory`
- Inventory page keeps its low-stock panel
- Reports: Floor / stock strip shows count + sample names
- CSV: `floor,low_stock_count` + optional sample line

## Out of this slice

- Real email / WhatsApp delivery (notifications app later — swap `notify_low_stock_stub`)
- Per-user dismiss / snooze
- Push to POS floor
- Auto-create PO from low-stock list
