# OrderMate — Multi-Tenant Restaurant Management SaaS

Danvelo Technologies' restaurant management product.

## Stack

- **Backend:** Django 5.2 LTS + DRF + PostgreSQL + JWT auth (Python 3.12)
- **Web:** Next.js 15 (admin + landing + login)
- **Mobile:** React Native CLI (bare, no Expo) staff app
- **Host:** `ordermate.danvelo.in`

## Quick start (local)

```bash
# Option A: SQLite (no Docker) — requires Python 3.12
cd backend && python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
USE_SQLITE=1 python manage.py migrate
USE_SQLITE=1 python manage.py seed_demo
USE_SQLITE=1 python manage.py runserver 8000

# Option B: Postgres via Docker
bash infra/setup-local.sh

# Web (separate terminal)
cd web && npm install && cp .env.example .env.local && npm run dev

# Mobile (separate terminal)
cd mobile && npm start
cd mobile && npm run android
```

## Demo credentials

Full list: **[LOGIN_CREDENTIALS.md](LOGIN_CREDENTIALS.md)**

Pending product work (ops speed + missing modules): **[docs/PENDING_DEVELOPMENT.md](docs/PENDING_DEVELOPMENT.md)**

| Role | Username | Secret | Restaurant code |
|------|----------|--------|-----------------|
| **Superadmin** | superadmin | superadmin123 | *(none)* |
| Admin (web) | admin | admin123 | *(not required)* |
| Staff (mobile app) | arjun | 1234 (PIN) | bigdaycafe |
| Staff (mobile app) | meera | 1234 (PIN) | bigdaycafe |

Restaurant usernames are **globally unique** across the platform — each admin/staff login belongs to one restaurant only. The web admin login needs username + password only. The mobile staff app still uses restaurant code to identify which restaurant the device is set up for.

## Superadmin — create restaurants & view logs

Danvelo platform staff use superadmin to onboard restaurants and audit their activity.

**Web UI:** http://localhost:3000/superadmin/login

| Page | URL |
|------|-----|
| Restaurants | `/superadmin` |
| Create restaurant | `/superadmin` → Create restaurant button |
| Restaurant logs | `/superadmin/restaurants/{id}/logs` |
| All platform logs | `/superadmin/logs` |

To create a restaurant like Big Day Cafe: log in → **Create restaurant** → fill name & code → check **Seed demo menu, tables & printers**.

**Logged actions:** restaurant created/updated, logins, orders, billing, settings changes.

**API:** `POST /api/auth/superadmin-login`, `GET/POST /api/superadmin/restaurants/`, `GET /api/superadmin/restaurants/{id}/logs/`, `GET /api/superadmin/logs/`

**Django admin** (alternative): http://localhost:8000/superadmin/

## Product naming

Product name lives in three swappable places only:
- `backend` → `PRODUCT_NAME` env var
- `web/src/brand.ts`
- `mobile/src/brand.ts`

Android `applicationId` is neutral: `in.danvelo.restaurant`

## API

All endpoints under `/api/`, authenticated with Bearer JWT except login routes.

## Tests

```bash
cd backend && USE_SQLITE=1 python manage.py test apps.tenants.tests
```

## Deployment

See [infra/deploy-ordermate.sh](infra/deploy-ordermate.sh) and [infra/nginx-ordermate.conf](infra/nginx-ordermate.conf).
