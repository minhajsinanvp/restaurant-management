# MeelMate ERP V2 Architecture

## Modular monolith

One Django project. Apps have clean boundaries. No cross-app model imports for domain coupling — use domain events instead.

## App layout

### Installed now (`INSTALLED_APPS`)

```
backend/
  config/           # settings, urls, celery
  apps/
    core/           # tenant, users, auth, staff, shifts, tax, branches, ops, enquiry
    audit/          # cross-cutting audit log
    sync/           # offline-sync engine skeleton
    catalog/ inventory/ billing/ orders/ tables/
    reporting/      # day-report aggregator (no models.py)
    printjobs/      # PrintJob queue + PrintAgent auth
web/                # Next.js: /pos /kds /admin /superadmin (:3000, Docker `web`)
pos/ admin/ kds/    # legacy packages — do not extend; UI is web/
```

### Later (not installed yet)

`notifications/` · `subscriptions/` · `hr/` · `biometric/` — waste lives under `inventory/`, not a separate app.

## Module template (every app)

`models.py` · `serializers.py` · `permissions.py` · `services.py` · `selectors.py` · `tests/` · `README.md`

## Events (not direct imports)

Example: Billing emits `sale_completed`; Inventory listens and deducts stock.

## Feature gating

`Plan` → `PlanFeature` → decorator/permission class. Never scatter `if tenant.plan == 'enterprise'`.
