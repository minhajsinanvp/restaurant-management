# MeelMate ERP V2 Learning Log

## 2026-09-06 — Branch cut

- Chose **orphan** `v2/foundation` so v2 does not inherit v1 Django/Next/mobile code.
- Product name stays **MeelMate**; logo copied to `brand/meelmate-logo.png`.
- Architecture knowledge lives in `docs/v2/brain/` until MCP Brain reconnects; entity family is **MeelMate ERP V2** (not OrderMate).

## 2026-09-06 — Why modular monolith

- Small team: microservices add network/deploy/debug cost without load need.
- Strict app boundaries + domain events ≈ maintainability of services without ops tax.
- Peel a module later only if a tenant's load demands it.

## 2026-09-06 — Why shared-schema multi-tenancy

- Many small shops: cheapest ops, easy migrations, SaaS cross-tenant metrics.
- Schema-per-tenant deferred until a client requires compliance isolation.

## 2026-09-06 — User.username composite

- Django forces `USERNAME_FIELD` globally unique; email alone cannot be unique-per-tenant.
- Pattern: `username = "{tenant.slug}__{email}"`, email unique_together with tenant.
