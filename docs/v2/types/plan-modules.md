# Plan modules

Ops-controlled feature keys per shop via `Plan` / `PlanFeature`. Never hardcode `if tenant.plan == 'enterprise'`.

## Catalog

| Key | Label | Depends on | Required in Small |
|-----|--------|------------|-------------------|
| `billing.pos` | Billing / POS | — | yes |
| `orders.kds` | Simple KOT | `billing.pos` | yes |
| `tables.floor` | Tables / floor | `orders.kds` | — |
| `hardware.print` | Print agent | `billing.pos` | — |
| `tenant.branches` | Multi-branch | — | — |
| `hr.biometric` | Biometric HR | — | — |

Source of truth in code: `backend/apps/core/plan_modules.py`.

## Cascade

- Disable parent → recursively disable dependents.
- Enable child → auto-enable required parents.
- Server enforces; ops UI mirrors for snappy toggles.

## Presets

| Preset | Modules |
|--------|---------|
| `small` (default) | `billing.pos`, `orders.kds` |
| `big` | small + `tables.floor`, `tenant.branches`, `hardware.print`, `hr.biometric` |
| `custom` | any set after toggles (inferred when not equal to small/big) |

## Per-tenant plan

Each cafe gets its own `Plan` (`shop_<slug>`). Edits never affect other shops. Tenants still on shared `pro_trial` are forked on first feature edit.

## Trial days

- Default: **14**
- Ops may set `trial_days` (1–365) on create or PATCH; `trial_ends_at = now + trial_days`.

## Ops API

- `GET /ops/modules/` — catalog + presets
- `POST /ops/tenants/` — `preset`, optional `features[]`, optional `trial_days`
- `GET|PATCH /ops/tenants/<id>/features/`
- `PATCH /ops/tenants/<id>/` — `trial_days`
