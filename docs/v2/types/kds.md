# KDS types — MeelMate ERP V2

Kitchen display for line bumps. Depends on Core auth + Orders.

Feature key: `orders.kds`

## Client

```
KdsApp {
  package: "kds/"          # Next.js App Router
  port_dev: 3002           # POS 3000 · admin 3001 · KDS 3002
  api_base: string
  tenant_slug: string
  auth_token: string
}
```

## Screens (slice 1)

1. **Login** — on `{slug}.meelmate.in/kds`: username + password. On apex: shop code + username + password
2. **Board** — poll `GET /api/v1/orders/kds/`
   - Ticket cards: table + order number + active lines
   - Bump line: `POST /api/v1/orders/lines/<id>/status/` `{ status }`
   - Flow: `preparing` → `ready` → `served`
   - Hide `void` / ignore already `served` on board (optional show served dimmed)
3. **Account** — self-serve change password (`/auth/password/`)

## Session

```
localStorage:
  meelmate.kds.tenant_slug
  meelmate.kds.token
  meelmate.kds.user
```

## Polling

Client poll every ~4s (no websocket yet).

## Out of this slice

- Sound alerts, station filters, course firing, print KOT, websocket push
