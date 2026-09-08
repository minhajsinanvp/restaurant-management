# Catalog types — MeelMate ERP V2

Menu domain. Depends on Core (`Tenant`). Billing/Inventory consume these later.

Feature key (plan gate): `catalog.menu`

## Category

```
Category {
  id: UUID
  tenant_id: UUID
  name: string
  slug: string              # unique per tenant
  sort_order: int           # lower = first
  is_active: bool
  created_at: datetime
  updated_at: datetime
}
```

## MenuItem

```
MenuItem {
  id: UUID
  tenant_id: UUID
  category_id: UUID
  name: string
  slug: string              # unique per tenant
  description: string
  base_price: Decimal       # never float
  currency_code: string     # ISO 4217, default tenant currency
  is_veg: bool | null       # India-friendly; null = unset
  is_active: bool
  sort_order: int
  created_at: datetime
  updated_at: datetime
}
```

## MenuItemVariant

Optional size / portion on an item.

```
MenuItemVariant {
  id: UUID
  tenant_id: UUID
  item_id: UUID
  name: string              # e.g. "Half", "Full"
  price: Decimal            # absolute sell price for this variant
  currency_code: string
  is_active: bool
  sort_order: int
}
```

If an item has **no** variants, POS uses `MenuItem.base_price`.
If it has variants, POS picks a variant `price` (base_price is fallback / display only).

## API (v1 slice)

- `GET  /api/v1/catalog/categories/` — list (header `X-Tenant-Slug`)
- `POST /api/v1/catalog/categories/` — create (auth + tenant)
- `PATCH /api/v1/catalog/categories/<id>/` — update name / sort_order / is_active
- `DELETE /api/v1/catalog/categories/<id>/` — soft-deactivate (`is_active=false`)
- `GET  /api/v1/catalog/items/` — list; `?category=<uuid>` optional
- `POST /api/v1/catalog/items/` — create (auth + tenant)
- `GET  /api/v1/catalog/items/<id>/` — detail + variants
- `PATCH /api/v1/catalog/items/<id>/` — update name / price / category / …
- `DELETE /api/v1/catalog/items/<id>/` — soft-deactivate (keeps order/invoice FKs)
- `POST /api/v1/catalog/items/<id>/variants/` — `{ name, price, sort_order? }`
- `PATCH /api/v1/catalog/variants/<id>/` — name / price / sort_order / is_active
- `DELETE /api/v1/catalog/variants/<id>/` — soft-deactivate

Delete is **soft** — hard delete blocked by `PROTECT` from orders/billing.
Inactive variants omitted from item list payloads. Re-adding same name reactivates row.

## Admin UI

- `/menu` — create + edit + deactivate categories, items, and variants

## Out of this slice

- Kitchen station routing, images, modifiers/addons tree
- Hard delete / purge inactive
- POS pick-variant UI (still uses first active variant when adding)
