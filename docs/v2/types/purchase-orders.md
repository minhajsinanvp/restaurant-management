# Purchase orders — MeelMate ERP V2

Order stock from a **Supplier** before delivery. Receive posts stock and closes PO lines (partial OK).

Feature key: `inventory.stock`

## Concept

| Term | Meaning |
|------|---------|
| **PO** | Intent to buy: supplier + branch + lines (qty × expected cost) |
| **Ordered** | Sent / confirmed (status only — no email yet) |
| **Receive against PO** | Delivery → `StockReceive` + bump `qty_received` on PO lines |
| **Partial** | Some lines still open |

## Status

```
PurchaseOrderStatus = "draft" | "ordered" | "partial" | "received" | "cancelled"
```

Transitions:
- create → `draft`
- `POST .../order/` → `ordered` (from draft)
- receive against PO → `partial` or `received`
- `POST .../cancel/` → `cancelled` (draft or ordered only; refuse if any qty received)

## Models

```
PurchaseOrder {
  id: UUID
  tenant_id: UUID
  branch_id: UUID
  supplier_id: UUID
  number: string                 # PO-0001 per tenant
  status: PurchaseOrderStatus
  expected_at: date | null
  notes: string
  reference: string              # supplier quote # optional
  created_by_id: UUID | null
  ordered_at: datetime | null
  created_at / updated_at
}

PurchaseOrderLine {
  id: UUID
  tenant_id: UUID
  purchase_order_id: UUID
  stock_item_id: UUID
  qty_ordered: Decimal           # > 0
  qty_received: Decimal          # default 0
  unit_cost: Decimal | null      # expected
}

StockReceive.purchase_order_id?: UUID | null   # optional link
```

## Rules

- ≥ 1 line on create; stock items same tenant + **same branch** as PO
- Supplier required (active preferred; inactive OK if already linked)
- Unique `(purchase_order, stock_item)` per PO
- `qty_received` never exceeds `qty_ordered` on a receive (cap or refuse over-receive)
- Over-receive: refuse with validation error
- Status after receive: all lines `qty_received >= qty_ordered` → `received`; else if any received → `partial`
- Cancel only when `qty_received` total = 0 and status in draft|ordered

## API

- `GET  /api/v1/inventory/purchase-orders/` — `?status=` (single or comma list e.g. `ordered,partial`) `?limit=` (branch-scoped via `X-Branch-Id`)
- `POST /api/v1/inventory/purchase-orders/` — create draft
- `GET  /api/v1/inventory/purchase-orders/<id>/`
- `POST /api/v1/inventory/purchase-orders/<id>/order/` — draft → ordered
- `POST /api/v1/inventory/purchase-orders/<id>/cancel/`

```
POST create {
  supplier_id: UUID
  expected_at?: date | null
  notes?: string
  reference?: string
  lines: Array<{
    stock_item_id: UUID
    qty_ordered: Decimal
    unit_cost?: Decimal | null
  }>
}
```

Receive (existing) also accepts:

```
purchase_order_id?: UUID
supplier_id?: UUID          # default from PO if omitted
lines: [...]                # stock_item must be on the PO; qty ≤ remaining
```

## Clients

- **Admin `/purchase-orders`** — create draft, mark ordered, cancel, list open POs  
- **Admin `/receive`** — optional PO picker (ordered/partial); posts `purchase_order_id`

## Out of this slice

- Email/WhatsApp send to supplier, multi-level approve, GST purchase invoice, supplier payments  
- Edit lines after ordered (use cancel + new PO)  
