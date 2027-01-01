# Offline sync — MeelMate ERP V2 (POS)

Staff tablet keeps working on flaky Wi‑Fi. Print agent / biometric stay deferred.

Plan module: none. There is no `sync.offline` switch; offline is part of `billing.pos`
(plan-modules.md).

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
  client_uuid: UUID           # = Idempotency-Key header on every send of this job
  method: "POST" | "PATCH"
  path: string                # e.g. "/orders/"
  body: object
  kind: string                # order.create | order.add_line | order.set_line_quantity |
                              # order.line_note | order.send_kitchen | order.parcel (no open bill,
                              # packing-charge.md) | order.bill | billing.pay | billing.close |
                              # expense.create (POST /expenses/, expenses.md; a money job) | …
  scope: string[] | null      # optional extra dependency keys (e.g. the order id of a line job)
  status: "pending" | "syncing" | "done" | "error"
  last_error: string          # human reason of the last failure ("" when none)
  error_status: number | null # HTTP status of the last failure (0 = network)
  error_code: string          # server error code (manager_approval_required, invoice_closed, …)
  error_hint: string          # next step for staff, shown under the reason
  attempts: number            # failed retryable attempts (drives backoff)
  next_attempt_at: number     # epoch ms; a pending job is not replayed before this
  user_id, tenant_slug        # owner — only flushed while the same user of the same shop is signed in
  branch_id                   # X-Branch-Id at queue time, replayed as-is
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
  totals: estimated from order lines with the shop's own tax settings (GST in the prices, tax off,
          composition) and each dish's GST rate from the cached menu, same maths as Quick bill
          (lib/pos/offlineBill.ts, 2027-01-01; was a flat 5% on top)
}
```

## Idempotency (server) — every POS mutation is replay-safe

The client sends `Idempotency-Key: <client_uuid>` on every queued job **and** on the
first online attempt made through `mutateOrQueue` (so a request that timed out, was
queued and is replayed later carries the same key).

Decorator `apps.sync.idempotency.idempotent` on the mutating views:

| App | Views |
|---|---|
| orders | `POST /orders/`, `…/lines/`, `…/send-kitchen/`, `…/cancel/`, `…/bill/`, `lines/<id>/status/`, `lines/<id>/void/`, `lines/<id>/seat/`, `lines/<id>/note/` (kitchen-notes.md), `lines/<id>/quantity/` |
| billing | `POST /billing/invoices/`, `…/lines/`, `…/close/`, `…/discard/`, `…/pricing/`, `…/buyer/` |

Rules:

- **No header → unchanged behaviour.** The header is optional; admin/KDS calls without it work as before.
- **Key format:** 1–128 chars of `A–Z a–z 0–9 . _ : -`, starting alphanumeric. Otherwise **400 `invalid_idempotency_key`**.
- **Record:** `IdempotencyRecord (tenant, key, user, method, path, view_name, request_hash, response_status, response_body, created_at)`, unique on `(tenant, key)`.
  - `request_hash` = sha256 of method + path + query + canonical JSON body (empty body = `{}`).
  - The record is inserted **in the same transaction as the mutation** (the view runs inside `transaction.atomic()`), so either both commit or neither does.
- **Only 2xx responses are recorded.** An error response (400/403/404/409…) or an exception leaves no record, so a later retry with the same key runs again (e.g. after a manager re-enables an item). An exception rolls the whole request back; a returned error keeps whatever the view committed (same as before).
- **Repeat, same key + same request** → the stored status and body, with `meta.replayed = true` and response header `Idempotent-Replayed: true`. `data` is identical to the first response; nothing is applied again (no duplicate line, no second KOT, no second audit row). Permission checks still run first.
- **Same key, different request** (other body, path or method) or **another user** → **409 `idempotency_conflict`**.
- **Concurrent requests with one key:** the second request's insert waits on the unique index until the first transaction ends. First committed → the second gets the stored response; first failed → the second runs. Exactly one applies.
- **Tenant isolation:** keys are per shop. The same key in shop B never sees or replays shop A's record (it simply runs in B).
- **Payments** (`POST …/payments/`) keep their own domain key (billing.md): body `idempotency_key`, falling back to the `Idempotency-Key` header. The generic decorator is deliberately **not** applied there, so a repeated payment keeps the lenient billing contract (200 + `meta.replayed`, works after close, reused key on another bill → 409).
- `order.create` / `order.bill` also keep their `client_uuid` dedupe (`Order.client_uuid`, `Invoice.client_uuid`); both layers agree.
- **Retention:** records only need to outlive the longest time a device can hold an unacknowledged job. `apps.sync.services.purge_old_idempotency_records(days=30) -> int` deletes older rows across all shops and returns the count (platform maintenance job, meant for a daily Celery beat task). `days < 1` is refused.
- **Transactions:** a keyed request runs the view inside one transaction, so anything a decorated view hands to a worker (Celery, notifications) must be sent with `transaction.on_commit`.

### Sync ledger (backward compatible)

`POST /api/v1/sync/transactions/ { transactions: [{ client_uuid, kind, payload }] }` is unchanged: it stores a ledger row per `(tenant, client_uuid)` and never applies anything. The sibling React Native app may still call it. The web POS no longer posts ledger rows: the `IdempotencyRecord` (same key as the job's `client_uuid`) is now the server-side record of every applied replay. New clients should replay the real endpoint with `Idempotency-Key` instead.

## Flush

1. On `online`, on **Sync now**, and every ~8s while online: one flush at a time per tab (flush lock). Rows stuck in `syncing` > 2 min go back to `pending`.
2. Walk the signed-in user's open jobs oldest-first (`created_at`, then id). Replay with the job's owner token, tenant and queued branch, plus `Idempotency-Key: client_uuid`. Payments always carry an `idempotency_key` (falls back to `client_uuid`).
3. **Dependencies keep strict order; unrelated jobs never wait.** A job's scope keys are: every UUID in its path, its explicit `scope`, `client_uuid` for `order.create` / `order.bill` (the bill's `client_uuid` is the provisional invoice id that queued pay/close paths use) and `table_id`. A job is held while an earlier job sharing a key is `error`, `syncing`, backing off, or failed in this pass. A line-only job (`/orders/lines/<id>/…`) with no explicit `scope` cannot be tied to its order, so it acts as a barrier for later `/orders/…` jobs (safe default; pass `scope: [orderId]` to make it precise).
4. Failure classification:

   | Response | Result |
   |---|---|
   | 401 / invalid token | job back to `pending` untouched, flush stops, session cleared (flushes after the same user signs in) |
   | network (0), 408, 425, 429, 5xx, non-JSON reply | stays `pending`, `attempts+1`, backoff `min(5 min, 10 s × 2^(attempts−1))`; network / 429 / 502–504 also end this pass |
   | 400, 403, 404, 409, other 4xx | `error` with a human reason + next step; never auto-retried |

   Known reasons: `manager_approval_required` (“Needs a manager PIN — dismiss, then redo on the ticket with a manager”), role/permission 403, `invoice_closed` / `invoice_void`, `idempotency_conflict`, `not_found`, validation / `order_error` / `billing_error` (server message).
5. On flushed `order.create` with `open_after_sync`: write **ReadyTicket** + emit event.
6. On flushed `order.bill`: map provisional invoice id (`client_uuid`) → real `order.invoice`; rewrite pending pay/close paths; emit invoice-resolved.
7. Done rows are deleted.

## UI

- Banner: Offline · N queued · Syncing… · **Queue** expands the list
- Each job: label · state (`waiting to retry` with countdown, `waiting for an earlier change`, `needs attention`) · reason · next step
- Error rows: **Retry** (re-sends with the same key) / **Dismiss**; money jobs (bill / pay / close) need the strong “not recorded” confirm
- Floor/menu read from cache when offline
- Create order / add line / send kitchen enqueue when network fails
- **Pending table:** one outbox `order.create` per table
- **Open after sync:** ReadyTicket → `/ticket/<id>`
- **Bill open offline:** provisional invoice + queue `order.bill`; pay/close may queue against provisional id (rewritten on flush)
- **Pay / close:** queue when offline (real or provisional invoice id)

## Out of this slice

- Full conflict UI / stock oversell reconciliation UI
- Exact GST on provisional totals (estimate only)
- KDS offline, background SyncManager (PWA shell: fe-platform)
- Server-side batch apply through `/sync/transactions/`
