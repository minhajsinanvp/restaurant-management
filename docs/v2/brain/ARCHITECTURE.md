# MeelMate ERP V2 Architecture

## Modular monolith

One Django project. Apps have clean boundaries. No cross-app model imports for domain coupling — use domain events instead.

## App layout (target)

```
backend/
  config/           # settings, urls, celery
  apps/
    core/           # tenant, users, auth, RBAC, base API
    audit/          # cross-cutting audit log
    notifications/  # SMS/WhatsApp/email (later)
    sync/           # offline-sync engine skeleton
    subscriptions/  # SaaS plan/trial (later)
    catalog/ inventory/ billing/ orders/ tables/
    hr/ biometric/ waste/ reporting/
pos/                # Next.js staff POS (login / floor / ticket)
admin/              # Next.js shop admin (tables / menu) — :3001
kds/                # Next.js kitchen display — :3002
```

## Module template (every app)

`models.py` · `serializers.py` · `permissions.py` · `services.py` · `selectors.py` · `tests/` · `README.md`

## Events (not direct imports)

Example: Billing emits `sale_completed`; Inventory listens and deducts stock.

## Feature gating

`Plan` → `PlanFeature` → decorator/permission class. Never scatter `if tenant.plan == 'enterprise'`.
