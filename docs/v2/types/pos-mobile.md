# POS mobile — MeelMate ERP V2

Bare React Native staff POS client (no Expo). Lives in sibling repo/folder **`meelmate-app`**.

Feature key: `billing.pos` (same as web POS).

## Client

```
PosMobileApp {
  package: "meelmate-app/"     # React Native CLI (android/ + ios/)
  api_base: string             # from react-native-config API_BASE_URL
  tenant_slug: string          # X-Tenant-Slug on every call
  auth_token: string           # DRF Token (Authorization: Token …)
  build_modes:
    hub:        # Android flavor hub — SHOP_CODE empty; user enters shop code
    shop:       # Android flavor shop — SHOP_CODE baked; hide shop field
}
```

Android application IDs:

- Main: `in.meelmate.pos`
- White-label: `in.meelmate.pos.<shopcode>` (alphanumeric slug)

## Auth (same API as web)

```
GET  /api/v1/public/shops/<slug>/
  → { exists, slug, name }

POST /api/v1/auth/login/
  headers: X-Tenant-Slug
  body: { username | email, password }
  → { token, user }

GET  /api/v1/tenant/me/
  → features must include billing.pos; optional current_branch.id

POST /api/v1/auth/logout/
```

Also send `X-Request-ID` and `X-Branch-Id` when branch is known.

## Screens (Phase 1)

1. **Shop code** — main build only; validates via public shops API
2. **Login** — username + password; white-label shows baked shop chip

## Screens (Phase 2 — floor)

3. **Floor** — `GET /tables/floor/`; tap free → `POST /orders/` with `table_id`; occupied opens ticket
4. **Takeaway** — `POST /orders/` with `table_label`; list `GET /orders/?no_table=1&active=1`
5. **Ticket stub** — loads `GET /orders/<id>/` (menu/pay later)
6. **Account** — session summary + logout; optional change shop (hub build)

Also on floor: branch picker, clock in/out (`/shifts/*`), today’s reservations, 8s poll.

## Build

- Main: `npm run android:main` in `meelmate-app`
- Shop: `SHOP_CODE=<slug> npm run android:shop`

Env keys: `API_BASE_URL`, `SHOP_CODE`, `APP_DISPLAY_NAME`, `APP_ID`.

Runbooks: `meelmate-app/docs/PHASE1.md`, `PHASE2.md`.

## Out of this slice

Ticket menu/pay, offline, print agent, iOS flavor schemes.
