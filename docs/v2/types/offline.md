# Offline sync — MeelMate ERP V2 (POS)

Staff tablet keeps working on flaky Wi‑Fi. Print agent / biometric stay deferred.

Feature key: `sync.offline`

## Why this before print / biometric

- No hardware required
- Shops already hit offline POS pain
- `apps.sync` + `client_uuid` already exist

## Client (POS)

```
OfflineCache {
  menu_items: MenuItem[]      # last good GET /catalog/items/
  floor: FloorRow[]           # last good GET /tables/floor/
  cached_at: datetime
}

OutboxEntry {
  id: string                  # local Dexie id
  client_uuid: UUID
  method: "POST" | "PATCH"
  path: string                # e.g. "/orders/"
  body: object
  kind: string                # order.create | order.bill | billing.pay | …
  status: "pending" | "syncing" | "done" | "error"
  last_error: string
  created_at: datetime
}

ReadyTicket {
  order_id: UUID
  table_id: UUID | null
  client_uuid: UUID
  created_at: datetime
}

ProvisionalInvoice {
  id: UUID                    # = bill client_uuid (local only until flush)
  number: "OFFLINE"
  totals: estimated from order lines (tax ~5% until server)
}
```

## Flush

1. On `online` + every ~8s while online: drain pending outbox oldest-first  
2. Replay HTTP with auth + tenant headers  
3. Also `POST /api/v1/sync/transactions/` with `{ client_uuid, kind, payload }` for server ledger (idempotent)  
4. Mark done / keep error for retry  
5. On flushed `order.create` with `open_after_sync`: write **ReadyTicket** + emit event  
6. On flushed `order.bill`: map provisional invoice id (`client_uuid`) → real `order.invoice`; rewrite pending pay/close paths; emit invoice-resolved

## Idempotency

- `order.create` always includes `client_uuid` (server dedups)  
- `order.bill` includes `client_uuid` → `Invoice.client_uuid` (server dedups)  
- Other mutations: outbox `client_uuid` recorded in sync ledger; replay once  

## UI

- Banner: Offline · N queued · Syncing… · **Queue** expands pending/error list  
- Error rows: last_error + **Retry** / **Dismiss**  
- Floor/menu read from cache when offline  
- Create order / add line / send kitchen enqueue when network fails  
- **Pending table:** one outbox `order.create` per table  
- **Open after sync:** ReadyTicket → `/ticket/<id>`  
- **Bill open offline:** provisional invoice + queue `order.bill`; pay/close may queue against provisional id (rewritten on flush)  
- **Pay / close:** queue when offline (real or provisional invoice id)

## Out of this slice

- Full conflict UI / stock oversell reconciliation UI  
- Exact GST on provisional totals (estimate only)  
- KDS offline, service worker PWA install, background SyncManager
