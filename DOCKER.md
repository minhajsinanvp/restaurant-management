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

Run on the server yourself (`ssh meelmate`) — not from local Docker Desktop:

```bash
git pull --ff-only          # if you have not pulled yet
./server_restart.sh         # API + web + Caddy (also pulls unless SKIP_PULL=1)

# or only one piece:
./backend_restart.sh
./frontend_restart.sh
```

Full list: `docs/v2/deploy/TEST_DROPLET.md` → **Server restart**.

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
