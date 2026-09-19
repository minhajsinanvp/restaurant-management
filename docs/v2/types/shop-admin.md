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

1. **Setup / home** — trial onboarding checklist (`/`, `onboarding.md`)
2. **Login** — shop code + email + password (same `/api/v1/auth/login/`)
3. **Platform ops** — `/ops` for Danvelo superadmin (`ops-admin.md`)
3. **Tables** — list + create + edit + soft-remove; block via `POST /tables/<id>/status/`
4. **Menu** — categories list/create; items list/create (`/catalog/categories/`, `/catalog/items/`)
5. **Staff** — create/deactivate/set-password (`/staff/`)
6. **Inventory** — stock create/adjust + recipe link (`/inventory/…`); suppliers (`/suppliers`); POs (`/purchase-orders`); receive (`/receive`); transfer (`/transfer`); waste (`/waste`); **low-stock banner** (shell) + email stub (`low-stock-alerts.md`)
7. **Reports** — `/reports` (day or date range + CSV; includes live low-stock count)
8. **Account** — self-serve change password (`/auth/password/`)

## Session

```
localStorage:
  meelmate.admin.tenant_slug
  meelmate.admin.token
  meelmate.admin.user
```

Separate from POS session keys so staff + manager can use same browser.

## Out of this slice

- Staff invite links / password reset email (owner set-password live — see `staff.md`)
