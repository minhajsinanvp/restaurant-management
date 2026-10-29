# Takeaway / no-table — MeelMate ERP V2

Walk-in / parcel tickets without a floor table. Same Order + KDS + bill flow.

Plan module: `billing.pos` (takeaway and KOT are POS billing; the kitchen screen is `orders.kds`,
plan-modules.md).

## Rules

- `table` = null
- `table_label` defaults to `"Takeaway"` when blank (override allowed, e.g. "Parcel · Ali")
- No `occupy_table` / `release_table`
- Recipe stock gate + deduct on bill close unchanged

## API

- `POST /api/v1/orders/` — omit `table_id`; optional `table_label`
- `GET /api/v1/orders/?no_table=1&active=1` — open takeaway tickets (not billed/cancelled)

## POS

- Floor: **New takeaway** + strip of active takeaway tickets
- Ticket route: `/ticket/[orderId]` (order-centric; dine-in may keep `/table/...`)
- Offline queue + open ticket after sync (see `offline.md`)

## Out of this slice

- (Daily token numbers: `takeaway-tokens.md`)
- (Packing charge on parcel orders: `packing-charge.md`; `Order.is_parcel` defaults to true here)
- Delivery address / phone fields
