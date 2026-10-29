# Inventory types — MeelMate ERP V2

Stock domain. Depends on Core (`Tenant`) + Catalog (`MenuItem` for recipe links).
Billing will call deduct-on-sale later via service (not yet wired).

Feature key: `inventory.stock`

## StockItem

What you keep in the store room (chicken, rice, oil, soft drinks).

```
StockItem {
  id: UUID
  tenant_id: UUID
  name: string
  sku: string                 # unique per tenant
  unit: string                # "kg" | "g" | "L" | "ml" | "pcs" | …
  qty_on_hand: Decimal        # never float
  reorder_level: Decimal      # low-stock when qty_on_hand <= reorder_level
  cost_per_unit: Decimal | null
  currency_code: string       # for cost
  is_active: bool
}
```

## StockMovement

Append-only ledger of qty changes (receive, adjust, future sale deduct, waste).

```
StockMovementKind = "receive" | "adjust" | "sale_deduct" | "waste" | "transfer_out" | "transfer_in"

StockMovement {
  id: UUID
  tenant_id: UUID
  stock_item_id: UUID
  kind: StockMovementKind
  qty_delta: Decimal          # + receive, - deduct
  qty_after: Decimal          # snapshot after change
  reason: string
  request_id: string          # optional correlation
  created_at: datetime
}
```

## RecipeComponent

Links a **menu item** to stock used when one unit is sold. A size uses its share of it:
`MenuItemVariant.recipe_share` (default 1; e.g. Quarter 0.25 — reporting.md § Item profit), so the
deduction at close is `qty_per_sale × recipe_share × quantity` (2026-10-24). The same share is used
by the credit-note restock (`restock_for_menu_return`) and the anti-oversell gate / reservations
(below); a line with no size uses the whole recipe (share 1). Each component's quantity is rounded
to the stock scale (3 places, half up) before it moves stock, so `qty_delta` and `qty_after` agree.
The sale movement's reason names the size: `sale:<item-slug>/<size>×<qty>`.

```
RecipeComponent {
  id: UUID
  tenant_id: UUID
  menu_item_id: UUID          # catalog.MenuItem
  stock_item_id: UUID
  qty_per_sale: Decimal       # amount of stock per 1 menu item sold
}
```

Example: Chicken Biryani → Chicken 0.250 kg + Rice 0.200 kg per Full plate; its Half size with `recipe_share` 0.5 uses 0.125 kg + 0.100 kg.

## API (this slice)

- `GET/POST /api/v1/inventory/items/`
- `GET/PATCH/DELETE /api/v1/inventory/items/<id>/` — update name/unit/reorder/cost; DELETE soft-deactivates (`is_active=false`)
- `POST /api/v1/inventory/items/<id>/adjust/` — body `{ kind, qty_delta, reason }`
- `GET/POST /api/v1/inventory/receives/` — multi-line purchase receive (`stock-receive.md`)
- `GET /api/v1/inventory/receives/<id>/`
- `GET/POST /api/v1/inventory/transfers/` — inter-branch move (`stock-transfer.md`)
- `GET /api/v1/inventory/transfers/<id>/`
- `GET/POST /api/v1/inventory/waste/` — categorized waste log + cost summary (`waste.md`)
- `GET /api/v1/inventory/low-stock/`
- `GET /api/v1/inventory/low-stock/summary/` — banner count + sample (`low-stock-alerts.md`)
- `POST /api/v1/inventory/low-stock/notify/` — email stub (log only)
- `GET /api/v1/inventory/movements/` — `?stock_item=<uuid>&kind=&limit=` (default 100, max 500)
- `GET/POST /api/v1/inventory/recipe-components/` — `?menu_item=<uuid>`. GET lists links of menu items still on the menu only (`menu_item.is_active`); a removed item keeps its links, so restoring it (Load demo, Superadmin restore) brings its recipe back. Links to a removed stock item are still listed, because they still gate sales of an active item.

## Admin UI

- Package: `admin/` route `/inventory`
- **Global Admin banner** when low-stock count > 0 (shell) — see `low-stock-alerts.md`
- Stock list (low-stock highlight) + create item
- Adjust: receive / adjust (`qty_delta` signed)
- **Receive / purchase:** `/receive` — multi-line delivery (`stock-receive.md`)
- **Transfer:** `/transfer` — move stock between branches (`stock-transfer.md`)
- Waste: prefer **`/waste`** (categories + cost) — see `docs/v2/types/waste.md`
- Movement history table (filter by item / kind)
- Recipe link: menu item → stock qty per sale

## Out of this slice

- Cursor/page pagination beyond limit
- Purchase orders / supplier master (see `stock-receive.md`); in-transit transfer workflow

## Anti-oversell

Available = `qty_on_hand` − reserved by open tickets (order lines not void, order not
cancelled, invoice missing or still open; plus quick-bill open invoice lines). Needs and
reservations both use the line's size share (`qty_per_sale × recipe_share × qty`).

`assert_menu_qty_available` runs on add order line / send kitchen / add invoice line.
Menu items with **no recipe** are not stock-gated.
