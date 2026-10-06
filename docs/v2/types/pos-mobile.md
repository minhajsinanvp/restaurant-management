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
POST /api/v1/auth/login/          # + X-Tenant-Slug
GET  /api/v1/tenant/me/           # gate billing.pos
POST /api/v1/auth/logout/
```

Also send `X-Request-ID` and `X-Branch-Id` when branch is known.

## Screens

### Phase 1 — login

1. **Shop code** — hub build only  
2. **Login** — username + password  

### Phase 2 — floor

3. **Floor** — `GET /tables/floor/`; open/create orders; takeaway; shifts; branches  
4. **Account** — logout  

### Phase 3 — ticket

5. **Ticket** — `GET /orders/<id>/` + catalog  
   - `POST .../lines/` add (variant + qty + seat)  
   - `POST .../lines/<id>/quantity/` · `.../void/`  
   - `POST .../send-kitchen/`  
   - `POST .../bill/` → `GET /billing/invoices/<id>/`  
   - `POST .../payments/` + `.../close/`  
   - `POST .../cancel/`  

### Phase 4 — receipt

6. **Receipt** — after pay+close → `GET /billing/invoices/<id>/receipt/`  
   - Share plain-text slip; back to floor  

### Phase 5 — pricing

7. **Discount / service charge** — on open bill via `POST /billing/invoices/<id>/pricing/`  

### Phase 6 — split bill

8. **Split bill** — checkbox lines / Bill seat chips / Bill all  
   - `POST /orders/<id>/bill/` with `{ line_ids? }` or `{ seat? }`  
   - `POST /billing/invoices/<id>/discard/` for unpaid open bill  
   - Pay+close one slice → bill remaining on same ticket  

## Build

- Main: `npm run android:main` in `meelmate-app`  
- Shop: `SHOP_CODE=<slug> npm run android:shop`  

Runbooks: `meelmate-app/docs/PHASE1.md` … `PHASE6.md`.

## Out of this slice

Offline queue, thermal print-agent, iOS flavor schemes.
