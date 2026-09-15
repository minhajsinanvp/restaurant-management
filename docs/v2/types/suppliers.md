# Supplier master — MeelMate ERP V2

Saved vendors for purchasing. Receive (and later PO) pick from this list instead of free-text only.

Feature key: `inventory.stock` (same as inventory; dedicated `inventory.suppliers` later if tier-gated)

## Concept

| Term | Meaning |
|------|---------|
| **Supplier** | Vendor you buy stock from (tenant-scoped) |
| **Receive** | Still posts stock via `StockReceive`; optional `supplier_id` + name snapshot |
| **PO** | Purchase order against supplier — see `purchase-orders.md` |


## Model

```
Supplier {
  id: UUID
  tenant_id: UUID
  name: string                 # required
  code: string                 # slug, unique per tenant (auto from name if blank)
  phone: string
  email: string
  gstin: string                # India GSTIN optional
  address: string
  contact_person: string
  notes: string
  is_active: bool              # soft-delete
  created_at / updated_at
}
```

`StockReceive.supplier` → optional FK `Supplier` (PROTECT if set).  
`StockReceive.supplier_name` remains a **snapshot** (filled from supplier.name when FK set; free-text still OK).

## Rules

- Name required; code unique per tenant
- Soft-delete: `is_active=false` (hidden from default pickers; history keeps FK)
- Cannot hard-delete if receives reference it (PROTECT)
- Receive: `supplier_id` XOR free-text `supplier_name` — both OK; if `supplier_id` set, snapshot name from supplier

## API

- `GET  /api/v1/inventory/suppliers/` — `?active=1` (default) | `active=0` | omit for all  
- `POST /api/v1/inventory/suppliers/` — create  
- `GET  /api/v1/inventory/suppliers/<id>/`  
- `PATCH /api/v1/inventory/suppliers/<id>/`  
- `DELETE /api/v1/inventory/suppliers/<id>/` — soft (`is_active=false`)

```
POST body {
  name: string
  code?: string
  phone?: string
  email?: string
  gstin?: string
  address?: string
  contact_person?: string
  notes?: string
}
```

Receive create also accepts:

```
supplier_id?: UUID
supplier_name?: string   # optional override / free-text when no id
```

## Clients

- **Admin `/suppliers`** — list + create/edit/deactivate  
- **Admin `/receive`** — supplier dropdown (active) + optional free-text fallback  

## Out of this slice

- Supplier statements, GST purchase invoices, payment terms  
- PO email/approve workflow extras (core PO landed: `purchase-orders.md`)
