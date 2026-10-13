# Branches (multi-location) — MeelMate ERP V2

One **Tenant** (brand / SaaS account) can own many **Branches** (physical shops).

Feature key: `tenant.branches` — required to create a **second** active branch (first/default always free).

## Concept

```
Tenant (democafe)
  ├── Branch main (default) — Indiranagar
  └── Branch koramangala
```

Menu / tax profiles stay **tenant-wide** (shared).  
Ops data is **branch-scoped**: tables, floor, reservations, orders, invoices, stock, shifts.

## Branch

```
Branch {
  id: UUID
  tenant_id: UUID
  code: string              # slug, unique per tenant — "main", "koramangala"
  name: string
  address: string
  gstin / fssai_license / state_code / phone: string   # bill overrides, blank = shop's (shop-profile.md)
  is_default: bool          # one default per tenant
  is_active: bool
  created_at / updated_at
}
```

## Rules

- Provision creates default branch `main` (name = tenant name)
- Existing rows backfilled to default branch
- `X-Branch-Id` or `X-Branch-Code` selects context; else → default branch
- Table code unique per **(tenant, branch)**
- Stock SKU unique per **(tenant, branch)**
- Creating 2nd+ active branch needs `tenant.branches` PlanFeature
- Soft-deactivate only (no hard delete if tables/orders exist) — deactivate OK

## API

- `GET/POST /api/v1/branches/`
- `GET/PATCH /api/v1/branches/<id>/`
- `POST /api/v1/branches/<id>/default/` — set default
- List/create ops (floor, tables, stock, …) honor request branch

## Clients

- **Admin `/branches`** — create / rename / set default / deactivate
- Session stores `branch_id`; API sends `X-Branch-Id`
- POS floor uses selected branch (picker when 2+)

## Out of this slice

- Transfer stock between branches — done (`stock-transfer.md`); per-branch menu overrides, subdomain per branch
