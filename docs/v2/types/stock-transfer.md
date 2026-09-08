# Inter-branch stock transfer — MeelMate ERP V2

Move qty from one branch stock row to another (same SKU). Atomic multi-line.

Feature key: `inventory.stock` (needs 2+ active branches; 2nd branch already gated by `tenant.branches`)

## Concept

| Term | Meaning |
|------|---------|
| **From** | Source branch — qty leaves |
| **To** | Destination branch — qty arrives |
| **SKU match** | Dest row found/created by same `sku` under dest branch |

Not a vendor purchase (see `stock-receive.md`). Not a waste write-off.

## Models

```
StockTransfer {
  id: UUID
  tenant_id: UUID
  from_branch_id: UUID
  to_branch_id: UUID
  number: string              # XFR-0001 per tenant
  notes: string
  transferred_at: datetime
  created_by_id: UUID | null
  created_at: datetime
}

StockTransferLine {
  id: UUID
  tenant_id: UUID
  transfer_id: UUID
  from_stock_item_id: UUID
  to_stock_item_id: UUID
  qty: Decimal                # > 0
  out_movement_id: UUID       # kind=transfer_out
  in_movement_id: UUID        # kind=transfer_in
}
```

## StockMovement kinds (new)

```
transfer_out   # negative qty_delta on source item
transfer_in    # positive qty_delta on dest item
```

## Rules

- `from_branch` ≠ `to_branch`; both active, same tenant
- ≥ 1 line; each `qty > 0`
- Line `stock_item_id` must belong to **from** branch
- Dest item: same `sku` on **to** branch — create if missing (copy name, unit, reorder_level, cost_per_unit, currency)
- Source must have enough `qty_on_hand` (refuse otherwise)
- Reason: `transfer:{number} → {to_code}` / `transfer:{number} ← {from_code}`
- Atomic: all lines or none

## API

- `GET  /api/v1/inventory/transfers/` — recent  
  - Default: transfers where **from** or **to** = request branch  
  - `?scope=all` — whole tenant  
  - `?limit=` (default 50, max 200)
- `GET  /api/v1/inventory/transfers/<id>/`
- `POST /api/v1/inventory/transfers/`

```
POST body {
  from_branch_id: UUID
  to_branch_id: UUID
  notes?: string
  transferred_at?: datetime
  lines: Array<{
    stock_item_id: UUID      # source branch item
    qty: Decimal
  }>
}
```

## Clients

- **Admin `/transfer`** — pick from/to branches, multi-line from source stock, recent list

## Out of this slice

- In-transit status / approve workflow, transfer fees, auto-reorder from central kitchen
