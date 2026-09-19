# MeelMate ERP V2 — local setup

Config uses **`local_settings.py`** (not `.env`). Gitignored. Examples are committed.

**Postgres everywhere** — laptop and production use the same DB engine (no SQLite).

## Quick start (API on host + Postgres/Redis in Docker)

```bash
# repo root — start only infrastructure
docker compose up -d db redis

cd backend
cp config/local_settings.example.py config/local_settings.py
# HOST must stay 127.0.0.1 when API runs on the host

/opt/homebrew/bin/python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py test apps.core.tests -v 2
python manage.py runserver
curl -s http://127.0.0.1:8000/health/
```

## Full stack in Docker

```bash
cp backend/config/local_settings.docker.example.py backend/config/local_settings.py
# HOST=db inside the API container; set real SECRET_KEY before public deploy
docker compose up --build
curl -s http://127.0.0.1:8000/health/
```

Command cheat sheet (up / down / rebuild / migrate / **wipe DB**): **[DOCKER.md](../../DOCKER.md)** at repo root.  
**First-time / fresh login:** repo root **[README.md](../../README.md)** → Initial setup.

| Where API runs | `DATABASES["default"]["HOST"]` |
|----------------|--------------------------------|
| Laptop (`runserver`) | `127.0.0.1` |
| Inside Compose `api` container | `db` |

## Wipe database and recreate login

```bash
# From repo root — DESTROYS all data
docker compose down -v
docker compose up -d --build
docker compose exec api python manage.py migrate

docker compose exec api python manage.py shell -c "
from apps.core.services import provision_trial_tenant
provision_trial_tenant(
    slug='myshop',
    name='My Shop',
    owner_email='owner@myshop.test',
    password='ChooseAStrongPassword',
)
"
```

Django admin: http://127.0.0.1:8000/admin/ (same email/password).  
POS/Admin/KDS login: shop code `myshop` + that email/password (forms have no default credentials).

## What goes in local_settings

- `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`
- `DATABASES` (Postgres)
- `CELERY_BROKER_URL`, `LOG_LEVEL`
- `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET`, `SMS_API_KEY`, `EMAIL_HOST_PASSWORD`, …

## Headers

- `X-Tenant-Slug: <slug>` — tenant resolution (Sprint 1)
- `X-Request-ID` — optional; echoed on every response
