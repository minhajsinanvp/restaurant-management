# Waste logging — MeelMate ERP V2

Record spoiled / expired / prep / plate waste against inventory. Builds on `StockMovement.kind=waste`.

Feature key: `inventory.stock` (same as inventory; dedicated `inventory.waste` later if tier-gated)

## Concept

Kitchen / store logs **qty removed** with a **category**. System writes a waste stock movement (negative delta) and exposes cost for the day/range.

## Categories

```
WasteCategory = "expired" | "spoiled" | "prep" | "plate" | "other"
```

| Code | Meaning |
|------|---------|
| expired | Past use-by / shelf life |
| spoiled | Bad quality before cook |
| prep | Trim / overcook / mise en place loss |
| plate | Guest leftover / returned plate |
| other | Catch-all (+ free-text notes) |

## Rules

- Qty logged is **positive**; service stores `qty_delta = −qty`
- Refuse if insufficient on-hand
- `waste_category` required on waste log API (generic adjust may leave blank)
- Cost = `abs(qty_delta) × stock_item.cost_per_unit` at log time (null cost → cost 0 in summary)
- Notes free text (optional)

## API

- `GET  /api/v1/inventory/waste/` — `?from=` · `?to=` · `?category=` · `?stock_item=` · `?limit=`
  - `data`: waste entries (movement + category + estimated_cost)
  - `meta`: `total_cost`, `currency_code`, `by_category`, `count`
- `POST /api/v1/inventory/waste/` — `{ stock_item_id, qty, category, notes? }`

## Clients

- **Admin `/waste`** — log form + day list + cost totals by category
- Inventory adjust still allows kind=`waste` (legacy); prefer `/waste` for category + reporting

## Out of this slice

- Separate `apps.waste` app, photo attach, auto-alert thresholds, COGS % of sales report
