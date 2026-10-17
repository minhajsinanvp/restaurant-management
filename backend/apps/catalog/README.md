# Catalog

Menu: categories, items, variants. Tenant-scoped. Types: `docs/v2/types/catalog.md`.

## Events

- Emits: none yet (Billing will listen later)
- Consumes: none

## Endpoints

- `GET/POST /api/v1/catalog/categories/`
- `GET/POST /api/v1/catalog/items/`
- `GET /api/v1/catalog/items/<uuid>/`
- `GET/POST /api/v1/catalog/kitchen-notes/`, `PATCH/DELETE …/kitchen-notes/<uuid>/` — preset
  kitchen notes, `kitchen_note_services.py` (`docs/v2/types/kitchen-notes.md`)
