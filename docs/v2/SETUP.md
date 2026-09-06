# MeelMate ERP V2 — local setup

Config uses **`local_settings.py`** (not `.env`). Gitignored. Examples are committed.

## Quick start (SQLite)

```bash
cd backend
/opt/homebrew/bin/python3.12 -m venv .venv   # or python3.12
source .venv/bin/activate
pip install -r requirements.txt
cp config/local_settings.example.py config/local_settings.py
# edit SECRET_KEY / DB if needed
python manage.py migrate
python manage.py test apps.core.tests -v 2
python manage.py runserver
curl -s http://127.0.0.1:8000/health/
```

## Docker Compose

```bash
# from repo root — local_settings must use HOST=db
cp backend/config/local_settings.docker.example.py backend/config/local_settings.py
# set a real SECRET_KEY + ALLOWED_HOSTS before any public deploy
docker compose up --build
curl -s http://127.0.0.1:8000/health/
```

Compose mounts `backend/config/local_settings.py` into the API container.

## What goes in local_settings

Fill in `local_settings.py` (declared empty in `settings.py`):

- `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`
- `DATABASES`
- `CELERY_BROKER_URL`, `LOG_LEVEL`
- `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET`, `SMS_API_KEY`, `EMAIL_HOST_PASSWORD`, …

## Headers

- `X-Tenant-Slug: <slug>` — tenant resolution (Sprint 1)
- `X-Request-ID` — optional; echoed on every response
