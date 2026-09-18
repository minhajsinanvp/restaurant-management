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
  - Builds subject/body from summary; **logs only** (no SMTP / Celery yet)
  - Returns `{ queued: false, channel: "log", count, sample_names, subject, body_preview }`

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

- Real email / WhatsApp (notifications app later)
- Per-user dismiss / snooze
- Push to POS floor
- Auto-create PO from low-stock list
