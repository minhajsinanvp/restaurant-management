# Catalog types — MeelMate ERP V2

Menu domain. Depends on Core (`Tenant`). Billing/Inventory consume these later.

Plan module: `catalog.menu` (plan-modules.md, switch since 2026-10-29).

## Category

```
Category {
  id: UUID
  tenant_id: UUID
  name: string
  slug: string              # unique per tenant
  sort_order: int           # lower = first
  is_active: bool
  image_url: string | null  # absolute URL when set; optional decorative art
  print_station: string     # PrintStation code for KOT routing ("" = branch default kitchen) — print-jobs.md
  created_at: datetime
  updated_at: datetime
}
```

Category image is **optional**. Guest menu may show it as a category tile; admin/POS never require it.
Storage: local `MEDIA_ROOT` for now (`catalog/<tenant_id>/categories/<id>.<ext>`).
Allowed uploads: **JPEG / PNG / WebP only**, max 2 MiB (`CATALOG_IMAGE_MAX_BYTES`), ≤ 25 MP
(`CATALOG_IMAGE_MAX_PIXELS`). The real format is checked with Pillow (`apps/catalog/uploads.py`),
not the extension or content type; SVG, GIF, HTML-renamed-to-.png and corrupt files → 400
`validation_error` with a clear `message` (e.g. "Image must be a JPEG, PNG or WebP file.",
"Image must be 2 MB or smaller."). Stored under the detected format's extension.
Default Kerala / sample seed attaches bundled PNGs from `apps/core/seed_assets/categories/` when a category has no image yet (idempotent).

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
  tax_profile_id: UUID | null  # null → tenant default TaxProfile
  is_active: bool           # false = removed from the menu (soft delete)
  is_available: bool        # false = not available right now (still listed) — item-availability.md
  promotion: Promotion | null  # on now: { id, started_at, ends_at, started_by } — promote-item.md
  sort_order: int
  image_url: string | null  # absolute URL when set; optional dish photo
  print_station: string     # station code override ("" = use the category's) — print-jobs.md
  packing_charge: Decimal   # per unit on parcel bills, ≥ 0, default "0.00" — packing-charge.md
  short_code: string        # 0–8 letters/digits, upper case, unique per shop when set — quick-bill.md § Short codes
  created_at: datetime
  updated_at: datetime
}
```

Item image is **optional** (same rules as category: JPEG/PNG/WebP ≤2 MiB, Pillow-verified).
Path: `catalog/<tenant_id>/items/<id>.<ext>`.
Default Kerala seed attaches bundled PNGs from `apps/core/seed_assets/menu-items/` when an item has no image yet (idempotent). Only dishes with approved sample art are seeded; dropped slugs are soft-deactivated on re-seed.

## MenuItemVariant

Optional size / portion on an item.

```
MenuItemVariant {
  id: UUID
  tenant_id: UUID
  item_id: UUID
  name: string              # e.g. "Half", "Full"
  short_name: string        # 0–6 characters, e.g. "H", "Qtr"; "" = first letter of name. Bills only:
                            # "Chicken Biriyani (H)" (receipt.md § Bill looks › Size short names)
  price: Decimal            # absolute sell price for this variant
  currency_code: string
  is_active: bool
  sort_order: int
  recipe_share: Decimal     # part of the item's recipe one unit of this size uses (default 1) — reporting.md § Item profit
}
```

If an item has **no** variants, POS uses `MenuItem.base_price`.
If it has variants, POS picks a variant `price` (base_price is fallback / display only).

### Sizes on the item form (2026-11-01)

Admin → Menu → Add / Edit item asks **Price: One price | Sizes**. One price = `base_price`.
Sizes = one row per size (name + full price), saved with the item in one request (`variants` below);
no base price box. A new item with sizes and no `base_price` gets the **lowest size price** as its
base price, so it still has a sensible price if every size is removed later. Editing never
recalculates the base price on its own (it changes only when `base_price` is sent). Short name and
recipe share stay in the Variants tab (a new size gets share 1 and no short name).

A new size's name is a **dropdown** (since 2026-11-01, was a typing box with suggestions): the shop's
size names, the same list as the Variants tab (Half, Full, Quarter, Regular, Small, Large, names added
there, names any item uses), minus names the other rows already have. Its last choice **+ New size…**
turns the row into a box for a name the list lacks, with **Pick from list** to go back; the new name
joins the list on save. A typed name the list already has in another case ("half") is saved with the
list's spelling ("Half"). Saved sizes show their name fixed (rename in the Variants tab). Web only, the
API is unchanged.

## API (v1 slice)

- `GET  /api/v1/catalog/categories/` — list (header `X-Tenant-Slug`)
- `POST /api/v1/catalog/categories/` — create (auth + tenant)
- `PATCH /api/v1/catalog/categories/<id>/` — update name / sort_order / is_active
  (`print_station` is **read-only** here since 2026-10-18, on categories and items: input is ignored,
  and a PATCH carrying only `print_station` → 400 "No fields to update". Superadmin sets it through
  KOT sections (categories, and single items since 2026-11-02), print-jobs.md § KOT sections. A code with no matching station in the order's branch
  falls back to the default kitchen station.)
- `DELETE /api/v1/catalog/categories/<id>/` — soft-deactivate (`is_active=false`)
- `POST /api/v1/catalog/categories/<id>/image/` — multipart field `image` (auth); replaces prior file
- `DELETE /api/v1/catalog/categories/<id>/image/` — clear image (auth)
- `GET  /api/v1/catalog/items/` — list; `?category=<uuid>` optional. A fixed number of queries for
  any menu size (2026-12-03 call audit: was +2 per dish): `tax_profile` is joined, the serializer
  gets `tenant` in its context and looks up the shop's own rate once, only when a dish has no
  active profile. Same `tax_rate` values as before (`apps/core/tests/test_call_costs.py`).
- `GET  /api/v1/catalog/items/top/?days=30` — most-sold active items (quick-bill.md § Short codes and top sellers)
- `POST /api/v1/catalog/items/` — create (auth + tenant); optional `short_code`; optional
  `variants: [{ name, price }]` (1–20 sizes, list order = size order). With `variants`, `base_price`
  is optional (omitted → lowest size price); without, it is required (400 `validation_error`
  `details.base_price` ["Enter a price, or add sizes."]).
- `GET  /api/v1/catalog/items/<id>/` — detail + variants
- `PATCH /api/v1/catalog/items/<id>/` — update name / price / category / is_available / short_code / …;
  optional `variants` = the item's **whole** size list after the save, in order (0–20):
  `{ id, price }` keeps that size (new price; name, short name and share kept), `{ name, price }` adds
  one (a removed size with that name comes back with its old share and short name), an active size not
  in the list is removed (soft). `[]` = no sizes (sells at `base_price`). Same transaction as the
  item fields; each kept / removed size with a change is audited as `catalog.variant.update`.
- Size rows (both): `name` trimmed, 1–64 characters, no two alike (any case); `price` ≥ 0, 2 places.
  400 `validation_error` `details.variants` for a bad row or list; 400 `catalog_error` "Size not
  found on this item" for an `id` that is not an active size of this item, "Each size needs its own
  name" for a repeat name.
- `POST /api/v1/catalog/items/<id>/promote/` `{ promoted: bool }` and `GET /api/v1/catalog/items/promoted/` — promote-item.md
  (`short_code` rules and errors: quick-bill.md § Short codes; removing an item clears its code)
- `POST /api/v1/catalog/items/availability/` — bulk available / not available (item-availability.md)
- `DELETE /api/v1/catalog/items/<id>/` — soft-deactivate (keeps order/invoice FKs)
- `POST /api/v1/catalog/items/<id>/image/` — multipart field `image` (auth); replaces prior file
- `DELETE /api/v1/catalog/items/<id>/image/` — clear image (auth)
- `POST /api/v1/catalog/items/<id>/variants/` — `{ name, price, sort_order?, recipe_share?, short_name? }`
  (`recipe_share` omitted → 1; re-adding a removed size keeps its old share and short name unless sent)
- `PATCH /api/v1/catalog/variants/<id>/` — name / price / sort_order / is_active / recipe_share / short_name
  (`recipe_share`: 0.001–99.999, at most 3 places, else 400 `validation_error`
  `details.recipe_share` ["Recipe share must be from 0.001 to 99.999."]; audited in
  `catalog.variant.update`)
- `short_name` (2026-10-30): spaces at the ends removed, then 0–6 characters, case kept as typed;
  "" clears it. 7+ → 400 `validation_error` `details.short_name` ["Short name can be up to 6
  characters."]; `null` → 400. Every variant in the API (create / update / delete reply, item
  list and detail `variants[]`) carries it.
- `DELETE /api/v1/catalog/variants/<id>/` — soft-deactivate

Delete is **soft** — hard delete blocked by `PROTECT` from orders/billing.
Inactive variants omitted from item list payloads. Re-adding same name reactivates row.

## Admin UI

- `/menu` — create + edit + deactivate categories, items, and variants

## Out of this slice

- Modifiers / add-ons: see `modifiers.md` (items gain `modifier_groups` + `modifier_group_ids`)
- Preset kitchen notes: see `kitchen-notes.md` (`/catalog/kitchen-notes/`)
- Item `packing_charge` (per unit, parcel orders): see `packing-charge.md`
- Available / not available (`is_available`, bulk toggle): see `item-availability.md`
- Bundled default images for every menu item (upload or future seed pack)
- Object storage (S3) for media — filesystem OK for local/staging
- Hard delete / purge inactive
