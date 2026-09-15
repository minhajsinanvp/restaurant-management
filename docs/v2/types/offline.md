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
  kind: string                # order.create | order.add_line | order.send_kitchen | billing.pay | billing.close | …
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
```

## Flush

1. On `online` + every ~8s while online: drain pending outbox oldest-first  
2. Replay HTTP with auth + tenant headers  
3. Also `POST /api/v1/sync/transactions/` with `{ client_uuid, kind, payload }` for server ledger (idempotent)  
4. Mark done / keep error for retry  
5. On flushed `order.create` with `open_after_sync`: write **ReadyTicket** (Dexie) + emit event

## Idempotency

- `order.create` always includes `client_uuid` (server dedups)  
- Other mutations: outbox `client_uuid` recorded in sync ledger; replay once  
- Invoice create already supports `client_uuid` (bill-from-scratch offline still deferred)

## UI

- Banner: Offline · N queued · Syncing… · **Queue** expands pending/error list  
- Error rows: last_error + **Retry** (reset to pending) / **Dismiss**  
- Floor/menu read from cache when offline  
- Create order / add line / send kitchen enqueue when network fails  
- **Pending table:** after offline `order.create`, tile shows `pending`; second tap ignored (one outbox job per table)
- **Open after sync:** ReadyTicket consumed on floor mount + live event → `/ticket/<id>` (survives leave-floor)
- **Pay / close:** if invoice already open, queue `billing.pay` / `billing.close` when offline; after sync staff reopens ticket or receipt when online
- **Bill open** (create invoice) requires online — need server invoice id

## Out of this slice

- Full conflict UI / stock oversell reconciliation UI  
- Offline bill-create (open invoice from order while offline)  
- KDS offline, service worker PWA install, background SyncManager
