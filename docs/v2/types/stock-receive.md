# Stock receive / purchase — MeelMate ERP V2

Vendor delivery into branch stock. Multi-line batch → `StockMovement.kind=receive` per line.

Feature key: `inventory.stock`

## Concept

| Term | Meaning |
|------|---------|
| **Receive** | Goods in from supplier (purchase / delivery) |
| **Adjust** | Manual correction (still via `/items/<id>/adjust/`) |
| **Line unit cost** | Optional; updates `StockItem.cost_per_unit` when set |

One **StockReceive** = one delivery note / vendor invoice for the **working branch**. Atomic: all lines post or none.

## Models

```
StockReceive {
  id: UUID
  tenant_id: UUID
  branch_id: UUID
  number: string              # RCV-0001 per tenant
  supplier_id: UUID | null    # optional FK — see suppliers.md
  supplier_name: string       # snapshot / free-text
  purchase_order_id: UUID | null  # optional — see purchase-orders.md
  reference: string           # vendor invoice / challan
  notes: string
  received_at: datetime
  created_by_id: UUID | null
  created_at: datetime
}

StockReceiveLine {
  id: UUID
  tenant_id: UUID
  receive_id: UUID
  stock_item_id: UUID
  qty: Decimal                # > 0
  unit_cost: Decimal | null
  movement_id: UUID           # StockMovement after post
}
```

## Rules

- ≥ 1 line; each `qty > 0`
- Stock items must belong to same tenant + **same branch** as receive
- Each line → `apply_stock_movement(kind=receive, qty_delta=+qty)`
- If `unit_cost` set → update `stock_item.cost_per_unit`
- Reason on movement: `receive:{number}` (+ supplier if present)
- Single-line adjust `kind=receive` still OK for quick fixes; prefer batch API for purchases

## API

- `GET  /api/v1/inventory/receives/` — recent receives for request branch  
  `?limit=` (default 50, max 200)
- `GET  /api/v1/inventory/receives/<id>/` — detail + lines
- `POST /api/v1/inventory/receives/` — create + post stock

```
POST body {
  purchase_order_id?: UUID   # receive against open PO
  supplier_id?: UUID         # optional Supplier master
  supplier_name?: string     # free-text or override snapshot
  reference?: string
  notes?: string
  received_at?: datetime     # default now
  lines: Array<{
    stock_item_id: UUID
    qty: Decimal             # > 0
    unit_cost?: Decimal | null
  }>
}
```

Response: receive header + lines (qty, unit_cost, movement_id, stock names).

## Clients

- **Admin `/receive`** — multi-line form + recent list (uses session `X-Branch-Id`)
- Inventory page single-line receive adjust remains for quick +1

## Out of this slice

- GST on purchase invoice UI  
- Supplier master: `suppliers.md`; PO: `purchase-orders.md`
