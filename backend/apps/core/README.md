# Core — tenant, auth, RBAC, plan gating, API envelope.

## Contract

- Types: `docs/v2/types/domain.md`, `docs/v2/types/api-envelope.md`
- Events emitted: none yet (Sprint 1)
- Events consumed: none yet

## Key endpoints

- `GET /health/`
- `GET /api/v1/tenant/me/` (header `X-Tenant-Slug`)
- `GET /api/v1/features/probe/` (auth + `billing.pos` feature)
