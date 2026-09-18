# Inventory

Stock items, movements, recipe links to Catalog. Types: `docs/v2/types/inventory.md`.

## Events (later)

- Will consume: `sale_completed` from Billing → deduct stock
- Emits: none yet

## Endpoints

- `GET/POST /api/v1/inventory/items/`
- `POST /api/v1/inventory/items/<uuid>/adjust/`
- `GET /api/v1/inventory/low-stock/`
- `GET /api/v1/inventory/low-stock/summary/`
- `POST /api/v1/inventory/low-stock/notify/` — email stub (log)
- `GET/POST /api/v1/inventory/recipe-components/`

Alerts: `docs/v2/types/low-stock-alerts.md`.
