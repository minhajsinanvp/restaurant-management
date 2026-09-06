# Orders / KDS types — MeelMate ERP V2

Kitchen + floor order lifecycle. Depends on Catalog. Can create Billing invoice when guest pays.

Feature key: `orders.kds`

Links to Tables via optional `table` FK; `table_label` still snapshotted for KDS/receipts.

## Order

```
OrderStatus = "open" | "in_kitchen" | "ready" | "served" | "billed" | "cancelled"

Order {
  id: UUID
  tenant_id: UUID
  number: string              # ORD-0001 per tenant
  status: OrderStatus
  table_id: UUID | null       # apps.tables.Table
  table_label: string         # snapshot from table.code (or free text)
  client_uuid: UUID | null    # offline idempotency
  notes: string
  invoice_id: UUID | null     # set when billed
  created_at / updated_at
}
```

## OrderLine

```
OrderLineStatus = "pending" | "preparing" | "ready" | "served" | "void"

OrderLine {
  id: UUID
  tenant_id: UUID
  order_id: UUID
  menu_item_id: UUID
  variant_id: UUID | null
  name_snapshot: string
  quantity: Decimal
  unit_price: Decimal         # snapshot for later bill
  status: OrderLineStatus
  kitchen_note: string        # "less spicy"
}
```

## Flow

1. Create **open** order (+ lines) → kitchen sees it as **in_kitchen** when sent  
2. KDS: list orders/lines in `pending|preparing`  
3. Mark line preparing → ready; order → ready when all active lines ready  
4. Served → guest eating  
5. **Bill:** create Invoice from order lines → link `invoice_id`, status `billed`  
6. Stock deduct still happens on **invoice close** (Billing), not on kitchen send

## API (this slice)

- `GET/POST /api/v1/orders/`
- `GET /api/v1/orders/<id>/`
- `POST /api/v1/orders/<id>/lines/`
- `POST /api/v1/orders/<id>/send-kitchen/` — open → in_kitchen
- `POST /api/v1/orders/lines/<id>/status/` — `{ status }`
- `GET /api/v1/orders/kds/` — kitchen queue
- `POST /api/v1/orders/<id>/bill/` — create invoice from lines

## Out of this slice

- Full table map / reservations, KOT print routing, course firing, split seats
