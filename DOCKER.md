# MeelMate ERP V2 — Docker cheat sheet

For beginners. Run all commands from the **repo root** (folder that contains `docker-compose.yml`).

```bash
cd /path/to/meelmate
```

Start **Docker Desktop** first (whale icon in menu bar).

---

## One-time setup

```bash
# 1. Copy Docker local settings (HOST=db). File is gitignored.
cp backend/config/local_settings.docker.example.py backend/config/local_settings.py

# 2. Edit SECRET_KEY / passwords if you want (password must match compose db service)
# 3. Build and start everything
docker compose up -d --build
```

Check API:

```bash
curl http://127.0.0.1:8000/health/
docker compose ps
```

---

## Daily: start / stop

| Goal | Command |
|------|---------|
| Start (background) | `docker compose up -d` |
| Start + show logs | `docker compose up` |
| Start + rebuild images | `docker compose up -d --build` |
| Stop (keep containers) | `docker compose stop` |
| Stop + remove containers (keep DB data) | `docker compose down` |
| Stop + **delete DB data** | `docker compose down -v` ← careful |
| Status | `docker compose ps` |
| Follow logs (all) | `docker compose logs -f` |
| Follow API logs only | `docker compose logs -f api` |

**Close project for the day (safe):**

```bash
docker compose stop
# or: docker compose down
```

**Open project again:**

```bash
docker compose up -d
```

Do **not** use `down -v` every day — that wipes Postgres data.

---

## Rebuild (when Dockerfile / requirements change)

```bash
# Rebuild API image and recreate container
docker compose up -d --build api

# Rebuild everything
docker compose up -d --build
```

Web fonts are **self-hosted** (`@fontsource/*`) — Docker build does **not** call Google Fonts.
If `next/font` Google errors appear in an old branch, pull latest or rebuild after this change.

Plain `restart` does **not** re-run `pip install`.

---

## Wipe DB / start over

**Full reset** (delete Postgres volume + recreate):

```bash
docker compose down -v
docker compose up -d --build
docker compose exec api python manage.py migrate
```

Then create a login (owner is `is_staff` → Django admin at `/admin/`):

```bash
docker compose exec api python manage.py shell -c "
from apps.core.services import provision_trial_tenant
provision_trial_tenant(
    slug='myshop',
    name='My Shop',
    owner_email='owner@myshop.test',
    password='ChooseAStrongPassword',
)
"
# Open http://127.0.0.1:8000/admin/
```

Or seed demo: `docker compose exec api python manage.py bootstrap_pos_demo`

**Flush only** (keep volume, empty tables):

```bash
docker compose exec api python manage.py flush --no-input
docker compose exec api python manage.py migrate
```

Full initial setup steps: repo root [`README.md`](README.md).

---

## Restart (settings / stuck process)

```bash
# After editing local_settings.py
docker compose restart api

# Restart all services
docker compose restart
```

### Production droplet (`meelmate` / `api.meelmate.in`)

The droplet runs `docker-compose.prod.yml`. Run these on the server yourself, not from local Docker
Desktop:

```bash
scripts/ci/deploy_staging.sh                       # deploy origin/staging (same as CI)
DEPLOY_REF=<sha> scripts/ci/deploy_staging.sh      # rollback / pin a commit
scripts/ops/compose.sh ps                          # prod compose with .env.prod
scripts/ops/compose.sh restart api
```

`server_restart.sh`, `backend_restart.sh` and `frontend_restart.sh` are for the dev compose only.
They refuse to run on a host that has `.env.prod`. Full runbook: [`docs/v2/OPS.md`](docs/v2/OPS.md).

---

## Django commands inside the container

API must already be running (`docker compose up -d`).

```bash
docker compose exec api python manage.py migrate
docker compose exec api python manage.py makemigrations
docker compose exec api python manage.py createsuperuser
docker compose exec api python manage.py shell
docker compose exec api python manage.py test apps.core.tests -v 2
```

Open a shell in the API box:

```bash
docker compose exec api sh
# exit with: exit
```

---

## What needs rebuild / restart / migrate?

| You changed | What to run |
|-------------|-------------|
| Normal `.py` code | Usually nothing (`--reload`); else `docker compose restart api` |
| `local_settings.py` | `docker compose restart api` |
| Models | `makemigrations` + `migrate` (see above) |
| `requirements.txt` or `Dockerfile` | `docker compose up -d --build api` |
| `docker-compose.yml` | `docker compose up -d` |

---

## Services (this project)

| Service | Role | Port on Mac |
|---------|------|-------------|
| `db` | Postgres 18 | `5432` |
| `redis` | Redis 8 | `6379` |
| `api` | Django / Gunicorn | `8000` |
| `web` | Next.js | `3000` |
| `worker`, `beat` | Celery (opt-in): `docker compose --profile celery up -d worker beat` | — |

Health: `curl http://localhost:8000/health/` is liveness. `curl http://localhost:8000/health/ready/`
is readiness: DB, Redis and migrations, with a 503 when one fails.

- Packages install in **`backend/Dockerfile`** (`pip install -r requirements.txt`), not in compose.
- Django config = **`backend/config/local_settings.py`** (mounted into container). For Docker, DB `HOST` must be `db`.

---

## Only DB + Redis (run Django on Mac with `.venv`)

```bash
docker compose up -d db redis
# then use local_settings.example.py with HOST=127.0.0.1 and runserver on Mac
```

---

## Useful debug

```bash
docker compose ps -a
docker compose logs db --tail 50
docker compose logs api --tail 50
docker compose exec db pg_isready -U meelmate -d meelmate
```

Pull newer images (Postgres/Redis tags):

```bash
docker compose pull
docker compose up -d
```

---

## Mental model

```text
docker compose up --build
        │
        ├─ build api image (Dockerfile → pip install)
        ├─ start db + redis + api
        └─ mount your code + local_settings into api

docker compose stop / down
        └─ pause or remove containers (data volume kept unless -v)
```

More setup detail: `docs/v2/SETUP.md` · versions: `docs/v2/VERSIONS.md`

---

## Production (droplet) — `docker-compose.prod.yml`

The dev `docker-compose.yml` is **for laptops only**. It bind-mounts the source, uses `--reload`,
runs `pip install` on start, publishes Postgres/Redis, and uses `meelmate/meelmate` passwords.
Production uses `docker-compose.prod.yml`. The full runbook (setup, Caddy, deploy/rollback,
backups, restore drill, monitoring, incidents) is [`docs/v2/OPS.md`](docs/v2/OPS.md).

| | dev `docker-compose.yml` | prod `docker-compose.prod.yml` |
|---|---|---|
| Source | bind-mounted `./backend` | baked into image (`backend/.dockerignore`) |
| Dependencies | `pip install` every start | installed at build (`SKIP_PIP_INSTALL=1`). The image also has the Postgres 18 client and boto3 for backups |
| Gunicorn | 1 worker, `--reload` | `(2*CPU+1)` workers, `--timeout 60`, max-requests recycling |
| Postgres / Redis ports | published on 0.0.0.0 | **not published** (internal network only) |
| Credentials | `meelmate/meelmate`, Redis no auth | from `.env.prod`; Redis `--requirepass` |
| Migrations | manual | one-shot `migrate` service; **api/worker do not start if it fails** |
| Celery | opt-in profile `celery` | `worker` always on, beat inside it (`-B`) |
| Backups | — | `backup` service: daily `pg_dump` + media tarball (+ Spaces), weekly restore drill |
| `/media/` | served by Django | served by Caddy from `MEDIA_DIR` (Django does not serve it) |
| Healthchecks | db only | db, redis, api (`/health/`), worker (+ beat), backup, web; light (no Python / Node start), every 30-60 s |
| Logs | unlimited | json-file rotated 10 MB × 5 per container |
| API / web ports | 0.0.0.0 | `127.0.0.1` only (host Caddy proxies; `deploy/Caddyfile.example`) |

```bash
cp backend/config/local_settings.docker.server.example.py backend/config/local_settings.py
cp .env.prod.example .env.prod && chmod 600 .env.prod      # fill secrets (OPS.md §1)
scripts/ci/deploy_staging.sh                               # build → backup → migrate → up → smoke
scripts/ops/compose.sh ps                                  # every service healthy, migrate Exited (0)
scripts/ops/compose.sh logs -f api worker
scripts/ops/compose.sh exec backup bash /opt/ops/backup.sh --tag manual
scripts/ops/compose.sh exec backup bash /opt/ops/restore_test.sh
scripts/ops/compose.sh run --rm --no-deps api python manage.py check --deploy
curl -sS http://127.0.0.1:8000/health/ready/
```

`local_settings.docker.server.example.py` sets `PRODUCTION = True` and reads secrets from the
environment. With `PRODUCTION` on, Django:
- enables HSTS (1y, subdomains, preload), the SSL redirect (except `/health/` and
  `/health/ready/`), secure session/CSRF cookies, `X-Frame-Options: DENY`, nosniff and
  `SECURE_PROXY_SSL_HEADER` for Caddy;
- stops serving `/media/`;
- **refuses to start** with a placeholder `SECRET_KEY` or the default Postgres password.

Throttle counters use Redis, shared by all workers. `NUM_PROXIES = 1` takes the client IP from
Caddy's `X-Forwarded-For`.

Switching an existing droplet from the dev-style stack is a one-time manual step. It covers the DB
volume name, the DB password, moving media, and stopping the old stack:
[OPS.md §2](docs/v2/OPS.md#2-first-switch-from-the-legacy-dev-style-stack-one-time).
