# Sync — offline replay safety

Contract: `docs/v2/types/offline.md`.

## Idempotency-Key (the real mechanism)

- POS clients send `Idempotency-Key: <client_uuid>` on every queued mutation and on the
  first online attempt of the same change.
- `apps.sync.idempotency.idempotent` wraps mutating function views (below `@api_view` /
  `@permission_classes`). It stores `IdempotencyRecord(tenant, key, user, method, path,
  request_hash, response_status, response_body)` in the same transaction as the mutation.
- Repeat with the same request → stored 2xx response (`meta.replayed`, header
  `Idempotent-Replayed: true`); different request or user → 409 `idempotency_conflict`;
  errors are never stored, so a retry runs again.
- Keys are unique per tenant; concurrent duplicates serialise on the unique index.
- Payments use their own domain key (`Payment.idempotency_key`, billing.md); the
  decorator is not applied to `…/payments/`.
- Retention: `apps.sync.services.purge_old_idempotency_records(days=30)`.

## Legacy ledger

- `POST /api/v1/sync/transactions/` with `{ "transactions": [ { client_uuid, kind, payload } ] }`
- Server dedups on `(tenant, client_uuid)` and stores only (never applies). Kept for
  backward compatibility (React Native POS); the web POS no longer posts here.
- Conflict/reconciliation for stock: later (Billing + Inventory)
