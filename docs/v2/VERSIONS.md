# MeelMate ERP V2 — runtime versions (latest / LTS policy)

Prefer **current LTS** when a project publishes one; otherwise **latest stable**.
No betas in prod. No SQLite. Re-check this file when bumping majors.

| Layer | Choice | Why |
|-------|--------|-----|
| Python | 3.13 | Latest stable well-supported by Django 5.2+ |
| Django | **5.2.x LTS** | Extended support ~Apr 2028 (`>=5.2.17,<5.3`). Newer feature line is 6.1 — stay on LTS for SaaS stability |
| DRF | 3.15+ | Current stable for Django 5.2 |
| PostgreSQL | **18** (alpine) | Latest stable major (not 15/16 leftovers on your machine) |
| Redis | **8** (alpine) | Latest stable major |
| Gunicorn / Celery / psycopg3 | current minors | See `requirements.txt` |
| Next.js (POS) | **15.x** | App Router; React 19 |

## Images

- `postgres:18-alpine`
- `redis:8-alpine`
- API: `python:3.13-slim` (`backend/Dockerfile`)

After first `docker compose pull`, delete old Images in Docker Desktop (`postgres:15`, `redis:7-alpine`) if unused.
