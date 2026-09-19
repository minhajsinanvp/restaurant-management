# MeelMate ERP V2

Scratch rebuild on orphan branch `v2/foundation`. Same product brand (**MeelMate**); new modular architecture.

- Roadmap: `restaurant-erp-architecture-roadmap.md`
- Brain mirror: `docs/v2/brain/`
- Types: `docs/v2/types/`
- Setup: `docs/v2/SETUP.md`
- **Docker (start/stop/rebuild):** [`DOCKER.md`](DOCKER.md)
- Versions: `docs/v2/VERSIONS.md` (Django 5.2 LTS, Postgres 18, Redis 8, Python 3.13)
- Config: `backend/config/local_settings.py` (gitignored; Postgres — copy from `*.example.py`)
- Logo: `brand/meelmate-logo.png`
- Backend: `backend/` (Django + DRF `/api/v1/`)
- POS: `pos/` (staff floor — `:3000`, see `pos/README.md`)
- Admin: `admin/` (tables + menu — `:3001`, see `admin/README.md`)
- KDS: `kds/` (kitchen board — `:3002`, see `kds/README.md`)
- Print agent: `print-agent/` (cafe USB — see `print-agent/CAFE_INSTALL.md`)

V1 on `staging` stays separate. Do not merge until intentional.

---

## Initial setup (local Docker — from zero)

Run from the **repo root**. Start **Docker Desktop** first.

### 1. Config (once)

```bash
cp backend/config/local_settings.docker.example.py backend/config/local_settings.py
# Optional: set a real SECRET_KEY in that file before any public deploy
```

### 2. Start stack + migrate

```bash
docker compose up -d --build
docker compose exec api python manage.py migrate
curl -s http://127.0.0.1:8000/health/
```

### 3. Create your first shop + login (pick one)

**A — Your own shop (recommended for Django admin)**

```bash
docker compose exec api python manage.py shell -c "
from apps.core.services import provision_trial_tenant
t = provision_trial_tenant(
    slug='myshop',
    name='My Shop',
    owner_email='owner@myshop.test',
    password='ChooseAStrongPassword',
)
print('slug=', t.slug)
print('email=owner@myshop.test')
print('Django admin: http://127.0.0.1:8000/admin/')
"
```

Then open **http://127.0.0.1:8000/admin/** and sign in with that email + password  
(shop code / `X-Tenant-Slug` for POS apps = `myshop`).

**B — Quick demo cafe (seed tables + menu)**

```bash
docker compose exec api python manage.py bootstrap_pos_demo
# slug=democafe  email=owner@democafe.test  password=pass12345
```

### 4. Frontends (optional local)

```bash
# POS :3000
cd pos && cp .env.local.example .env.local && npm install && npm run dev

# Shop admin :3001
cd admin && cp .env.local.example .env.local && npm install && npm run dev

# KDS :3002
cd kds && cp .env.local.example .env.local && npm install && npm run dev
```

Login forms are empty — use the slug / email / password from step 3.

---

## Wipe everything (drop DB) and start clean

**Destroys all Postgres data** (tenants, users, orders). Use when you want a blank DB.

```bash
# From repo root
docker compose down -v
docker compose up -d --build
docker compose exec api python manage.py migrate
# then create login again (step 3 above)
```

Flush tables **without** deleting the Docker volume (same DB, empty tables):

```bash
docker compose exec api python manage.py flush --no-input
docker compose exec api python manage.py migrate
# create login again (step 3)
```

More Docker commands: [`DOCKER.md`](DOCKER.md).
