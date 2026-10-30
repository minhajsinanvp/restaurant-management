# Audit — append-only log for sensitive domain changes.

## Contract

- Write via `apps.audit.services.record_audit` / `audit_request` (`audit_login` for sign-ins)
- Modules must not import other modules' models to audit; pass object_type/object_id strings
- Always attach `request_id` when available
- A new action needs an entry in `describe.REGISTRY` (kind, chip label, sentence); `tests/test_describe.py` scans the backend and fails on a missing one
- Money in sentences is a `{m:<amount>}` token, never a currency symbol

## Reads

- `GET /api/v1/audit/logs/` — shop viewer (`views.py`), plain rows + `kind=` + `meta.counts`
- `GET /api/v1/ops/activity/` — Superadmin Activity (`ops_views.py`), every shop incl. Audit log off
- `describe.py` — registry, bulk lookups (`Lookups`), Needs a look rules; `selectors.py` — filters, counts

Types: `docs/v2/types/audit.md`.

## Events

- Consumes: none yet (signals per module in later sprints)
- Emits: none
