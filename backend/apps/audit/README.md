# Audit — append-only log for sensitive domain changes.

## Contract

- Write via `apps.audit.services.record_audit`
- Modules must not import other modules' models to audit; pass object_type/object_id strings
- Always attach `request_id` when available

## Events

- Consumes: none yet (signals per module in later sprints)
- Emits: none
