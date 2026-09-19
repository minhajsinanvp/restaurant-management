# POS types — MeelMate ERP V2

Staff floor / take-order client. Consumes Core auth, Tables, Catalog, Orders, Billing.

Feature key: `billing.pos`

## Client

```
PosApp {
  package: "pos/"          # Next.js App Router PWA (online-first slice)
  api_base: string         # e.g. http://127.0.0.1:8000/api/v1
  tenant_slug: string      # X-Tenant-Slug on every call
  auth_token: string       # DRF Token (Authorization: Token …)
}
```

## Auth (API)

```
POST /api/v1/auth/login/
  headers: X-Tenant-Slug
  body: { username | email, password }
  → { token, user: { id, username, email, role } }

POST /api/v1/auth/logout/   # auth required — deletes token
GET  /api/v1/auth/me/       # auth required — current user + tenant summary
POST /api/v1/auth/password/ # self-serve — see auth.md
```

Login resolves shop handle `login_name`; Django key is `{slug}__{login_name}`. Email still accepted.

## Screens (slice 1)

1. **Login** — on `{slug}.meelmate.in`: username + password (slug from Host). On apex `meelmate.in/pos/login`: shop code + username + password, then handoff to cafe origin. API still gets `X-Tenant-Slug`.
2. **Floor** — `GET /tables/floor/` tiles (free / occupied / reserved / blocked)
3. **Ticket** — open or create order for a table; add catalog lines (optional seat); send-kitchen; split bill by seat/lines → split pay → close when due = 0
4. **Account** — change own password

## Screens (slice 2)

- Pay method: `cash` | `upi` | `card` (manual UPI/card record)
- Cancel ticket (releases table)
- Fire-new: send kitchen again when pending lines exist after first fire

## Screens (takeaway)

- Floor **New takeaway** → `POST /orders/` without `table_id`
- Active takeaway tiles → `/ticket/[orderId]`
- Offline takeaway queues; opens ticket after sync (same as tables)
- Types: `docs/v2/types/takeaway.md`

## Screens (variants)

- Ticket: item with **2+** variants → size picker sheet → `POST .../lines/` with `variant_id`
- 0 variants → base price; 1 variant → add that variant directly

## Session storage (browser)

```
localStorage:
  meelmate.pos.tenant_slug
  meelmate.pos.token
  meelmate.pos.user   # JSON snapshot
```

## Offline (later)

Dexie queue + `apps.sync` ingest. **Landed:** see `docs/v2/types/offline.md` (cache, outbox, ReadyTicket, queue UI, pay/close queue).

## Out of this slice

- KDS display app, print agent (ESC/POS), split bill, Dexie offline
- Receipt browser preview: see `docs/v2/types/receipt.md`
