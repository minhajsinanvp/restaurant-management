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
- `GET  /api/v1/catalog/items/` — list; `?category=<uuid>` optional
- `POST /api/v1/catalog/items/` — create (auth + tenant)
- `GET  /api/v1/catalog/items/<id>/` — detail + variants

## Out of this slice

- Kitchen station routing, images, modifiers/addons tree, recipe→inventory link (later Inventory).
