# Sync — offline idempotent ingest skeleton.

## Contract

- Client generates UUID at transaction creation (idempotency key)
- `POST /api/v1/sync/transactions/` with `{ "transactions": [ { client_uuid, kind, payload } ] }`
- Server dedups on `(tenant, client_uuid)`
- Conflict/reconciliation for stock: later (Billing + Inventory)

## Events

- Modules register sync kinds later; do not fork per-module sync engines
