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

V1 on `staging` stays separate. Do not merge until intentional.
