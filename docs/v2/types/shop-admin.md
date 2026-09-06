# Shop admin types — MeelMate ERP V2

Owner/manager setup UI. Not POS floor. Depends on Core auth, Tables, Catalog.

Feature key: `billing.pos` (same tenant; role owner/manager preferred)

## Client

```
ShopAdminApp {
  package: "admin/"          # Next.js App Router
  port_dev: 3001             # POS stays on 3000
  api_base: string
  tenant_slug: string        # shop code → X-Tenant-Slug
  auth_token: string
}
```

## Screens (slice 1)

1. **Login** — shop code + email + password (same `/api/v1/auth/login/`)
2. **Tables** — list + create (`POST /tables/`); status nudge via `POST /tables/<id>/status/`
3. **Menu** — categories list/create; items list/create (`/catalog/categories/`, `/catalog/items/`)
4. **Staff** — create/deactivate logins (`/staff/`)
5. **Inventory** — stock create/adjust + recipe link (`/inventory/…`)
6. **Day report** — `/reports`

## Session

```
localStorage:
  meelmate.admin.tenant_slug
  meelmate.admin.token
  meelmate.admin.user
```

Separate from POS session keys so staff + manager can use same browser.

## Out of this slice

- Edit/delete APIs, variants editor
- Inventory movement history UI
- Staff invite links / password reset email (create+deactivate live — see `staff.md`)
