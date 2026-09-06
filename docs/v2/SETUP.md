# MeelMate ERP V2 — local setup

## Quick start (SQLite)

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
export DATABASE_ENGINE=sqlite
python manage.py migrate
python manage.py runserver
curl -s http://127.0.0.1:8000/health/
```

## Docker Compose

```bash
docker compose up --build
```

API: `http://127.0.0.1:8000/health/`

## Headers

- `X-Tenant-Slug: <slug>` — tenant resolution (Sprint 1)
- `X-Request-ID` — optional; echoed on every response
