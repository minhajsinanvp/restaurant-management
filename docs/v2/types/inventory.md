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

## RecipeComponent (REMOVED 2026-12-12)

> **Removed for every shop** (production-vs-sales.md § Old recipe removed): no screen, no API
> (`/inventory/recipe-components/`, `/inventory/recipes/<id>/` are gone), sales no longer check or
> take stock, credit notes put nothing back. Rows are kept in the table only. Recipes now live in
> Production (`/production/recipes/`). `StockItem.usable_pct` (1–100, default 100) is new. The
> text below is history.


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
- `GET/POST /api/v1/inventory/recipe-components/` — `?menu_item=<uuid>`. GET lists links of menu items still on the menu only (`menu_item.is_active`); a removed item keeps its links, so restoring it (Load demo, Superadmin restore) brings its recipe back. Links to a removed stock item are still listed, because they still gate sales of an active item. Each row also carries `stock_item_unit`, `stock_item_cost_per_unit` (string | null) and `stock_item_is_active` (2026-10-31, for the recipe form's cost). POST adds or replaces one link (`qty_per_sale` ≥ 0.001 since 2026-10-31; it took 0 and negatives) and is audited as `inventory.recipe.save`.
- `PUT /api/v1/inventory/recipes/<menu_item_id>/` — **one dish's whole recipe in one save** (2026-10-31, § Recipe per dish).
- `DELETE /api/v1/inventory/recipes/<menu_item_id>/` — remove every link of one dish.

## Recipe per dish (2026-10-31)

Admin → Stock → Recipes edits a dish's recipe as one form (pick the dish once, many ingredient
rows, one Save) instead of one link per click; links could not be edited or removed before.

`PUT /inventory/recipes/<menu_item_id>/` body:

```
{ components: [{ stock_item_id: UUID, qty_per_sale: Decimal }] }   # 1–50 rows
```

- Replaces the dish's recipe in one transaction (the menu item row is locked, so two saves of
  one dish run one after the other): a stock item in the list is added or gets its new quantity,
  a linked stock item missing from the list is unlinked. Rows of other dishes are untouched.
- `qty_per_sale` 0.001 – 99 999 (3 decimals); each stock item at most once; empty list → 400
  (use DELETE). The menu item must be the shop's and on the menu (404 `not_found` otherwise); a
  stock item of another shop → 404. A **removed** stock item (`is_active=false`) can stay at any
  quantity when it is already linked, but cannot be newly linked (400 `validation_error`).
- `200` → `data`: the dish's links after the save (`RecipeComponentSerializer`, stock name order).
- Audit `inventory.recipe.save` (object `MenuItem`): `name`, `added[{name, qty, unit}]`,
  `removed[{name, qty, unit}]`, `updated[{name, before, after, unit}]`, `lines[{name, qty, unit}]`
  (the recipe after the save); no row when nothing changed. The old single-link POST writes the
  same action.

`DELETE /inventory/recipes/<menu_item_id>/` → `200 { deleted: n }`; 404 `not_found` when the dish
has no recipe. Audit `inventory.recipe.delete`: `name`, `lines[{name, qty, unit}]`. Stock already
deducted by past sales stays; Profit per item costs today's recipe, so the dish shows "no recipe"
there for past periods too.

Both need `inventory.write` (owner / manager) and the Stock module (`inventory-recipe-detail` →
`inventory.stock` in `module_gates.py`).

**Admin UI.** The Recipes tab lists **one row per dish**: name, ingredient names under it, dish
cost and its share of the menu price, Edit and Delete. Dish cost = the sum of its rows, each row
`qty_per_sale × cost_per_unit` rounded to 2 decimals half up (so the rows shown add up); an
ingredient without a unit cost leaves the cost partial ("No cost for N"). Price = the size whose recipe share is 1 (first by sort), else the item's
`base_price`; % = cost ÷ that menu price (as typed, GST not taken off). The drawer form: dish
(a dish that already has a recipe is marked and opens its rows), rows Ingredient · Qty per plate ·
Unit · Cost · ✕, **Add ingredient**, live **Dish cost ₹X · N% of ₹Y**, Save recipe / Cancel.
Delete asks first.

## Admin UI

- Package: `admin/` route `/inventory`
- **Global Admin banner** when low-stock count > 0 (shell) — see `low-stock-alerts.md`
- Stock list (low-stock highlight) + create item
- Adjust: receive / adjust (`qty_delta` signed)
- **Receive / purchase:** `/receive` — multi-line delivery (`stock-receive.md`)
- **Transfer:** `/transfer` — move stock between branches (`stock-transfer.md`)
- Waste: prefer **`/waste`** (categories + cost) — see `docs/v2/types/waste.md`
- Movement history table (filter by item / kind)
- Recipes: one row per dish, one form per dish's whole recipe, edit / delete (§ Recipe per dish)

## Out of this slice

- Cursor/page pagination beyond limit
- Purchase orders / supplier master (see `stock-receive.md`); in-transit transfer workflow

## Anti-oversell

Available = `qty_on_hand` − reserved by open tickets (order lines not void, order not
cancelled, invoice missing or still open; plus quick-bill open invoice lines). Needs and
reservations both use the line's size share (`qty_per_sale × recipe_share × qty`).

`assert_menu_qty_available` runs on add order line / send kitchen / add invoice line.
Menu items with **no recipe** are not stock-gated.


## Paid bill always closes (slice 1, Q4, 2026-11-07)
The sale deduction on bill close may take stock **below 0** (`apply_stock_movement(..., allow_negative=True)` from `deduct_for_menu_sale` only); the item then shows on the low-stock list. Waste, adjust, transfer and receive still refuse to go below 0 ("Insufficient stock"). The add-to-order check (`assert_menu_qty_available`) is unchanged: it still stops adding a dish when stock is short.
