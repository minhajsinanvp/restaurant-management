# MeelMate test — `meelmate.in` + local USB print agent

> **Superseded for the server stack (2026-10-17):** the droplet now runs `docker-compose.prod.yml`
> through `scripts/ci/deploy_staging.sh`. Use [`docs/v2/OPS.md`](../OPS.md) for setup, Caddy,
> deploy/rollback, backups and monitoring. The `docker compose restart`, `server_restart.sh` and
> systemd frontend steps below are historical. The print-agent sections still apply.

**Server:** `165.22.223.64` (hostname `meelmate`)  
**Domain:** `meelmate.in`  
**Print:** cafe Mac runs agent → pulls `PrintJob` from API over HTTPS → USB Food Chow

```
POS / Admin (browser)
        │ HTTPS
        ▼
   meelmate.in / api.meelmate.in   ←── droplet Docker (api + db + redis)
        ▲
        │ HTTPS poll
   print-agent (Mac + USB)   ←── never on server
```

Agent SSH to this droplet is **you only** (`ssh meelmate`). Cursor agent cannot.

---

## Server restart (production droplet)

SSH as root (you run these — not the Cursor audit user):

```bash
ssh meelmate
```

**Code path:** prefer `/home/meelmate/code` if frontends live there; else `/opt/meelmate`.

### API only (most common)

```bash
cd /home/meelmate/code   # or: cd /opt/meelmate
docker compose restart api
curl -sI https://api.meelmate.in/health/
```

### All Docker services (api + db + redis)

```bash
cd /home/meelmate/code
docker compose restart
docker compose ps
```

### After `git pull` / code or deps change

```bash
cd /home/meelmate/code
git pull --ff-only origin staging
docker compose up -d --build
docker compose exec api python manage.py migrate
docker compose restart api
curl -sI https://api.meelmate.in/health/
```

### Frontends (POS / Admin / KDS)

```bash
sudo systemctl restart meelmate-pos meelmate-admin meelmate-kds
sudo systemctl status meelmate-pos meelmate-admin meelmate-kds --no-pager
```

### Caddy (TLS / reverse proxy)

```bash
sudo systemctl reload caddy
# hard restart if needed:
# sudo systemctl restart caddy
```

### Full stack bounce (API + frontends)

```bash
cd /home/meelmate/code
docker compose restart api
sudo systemctl restart meelmate-pos meelmate-admin meelmate-kds
sudo systemctl reload caddy
curl -sI https://api.meelmate.in/health/
```

### Restart (repo root)

On server (after `git pull`):

```bash
cd /home/meelmate/code
./server_restart.sh      # git pull + API + web + Caddy
```

---

## 0) DNS first

Check:

```bash
dig +short meelmate.in     # should be 165.22.223.64
dig +short api.meelmate.in # should be 165.22.223.64
```

**As of 2026-09-10:** `api.meelmate.in` → droplet OK; apex `meelmate.in` still `167.71.233.17` — fix apex A record when you can. API deploy can use `api.` only.
---

## 1) Droplet prep (on server)

```bash
ssh meelmate

# 1GB RAM — add swap or compose will OOM
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab

apt-get update
apt-get install -y docker.io docker-compose-v2 git rsync ufw curl
systemctl enable --now docker

ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
# optional direct API while testing Caddy:
ufw allow 8000/tcp
ufw --force enable
```

---

## Deploy via GitLab CI (preferred)

See **[CI_CD.md](./CI_CD.md)**:

1. Push `v2/foundation` → CI opens MR → `staging` (you merge)
2. Merge to `staging` → droplet runner pulls `/home/meelmate/code` and restarts api+web

## Deploy via GitLab `staging` (manual pull)

Mac → push → GitLab → droplet `git pull`. No rsync of whole tree.

```text
laptop (v2/foundation or staging)
    git push origin staging
         ▼
  GitLab minhajsinan/meelmate
         ▼
  ssh meelmate → /opt/meelmate → git pull origin staging
         ▼
  docker compose up -d --build && migrate
```

### On laptop (after you commit)

```bash
# merge or push your branch into staging, then:
git push -u origin staging
# if staging only exists locally / on github:
#   git push origin staging:staging
```

### On server (one-time clone)

```bash
ssh meelmate
apt-get install -y git docker.io docker-compose-v2
# deploy key or root's GitLab SSH key must read the repo
cd /opt
git clone -b staging git@gitlab.com:minhajsinan/meelmate.git meelmate
cd meelmate
cp backend/config/local_settings.docker.server.example.py backend/config/local_settings.py
# edit SECRET_KEY — file is gitignored, stays on server only
```

### On server (every update)

```bash
cd /opt/meelmate
git fetch origin
git checkout staging
git pull --ff-only origin staging
docker compose up -d --build
docker compose exec api python manage.py migrate
curl -s http://127.0.0.1:8000/health/
```

**Never commit:** `local_settings.py`, `print-agent/config.yaml`, `.env`, tokens.  
Print agent stays on cafe Mac; only `api_base` points at `https://api.meelmate.in/api/v1`.

### Alternate: rsync

Use rsync only for hot-fix without push. Prefer GitLab `staging` for the droplet.
Edit `backend/config/local_settings.py` on server:

```python
DEBUG = False
SECRET_KEY = "<long-random-string>"
ALLOWED_HOSTS = [
    "meelmate.in",
    "www.meelmate.in",
    "api.meelmate.in",
    "pos.meelmate.in",
    "admin.meelmate.in",
    "kds.meelmate.in",
    "165.22.223.64",
    "localhost",
]
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOWED_ORIGINS = [
    "https://meelmate.in",
    "https://www.meelmate.in",
    "https://pos.meelmate.in",
    "https://admin.meelmate.in",
    "https://kds.meelmate.in",
]
CSRF_TRUSTED_ORIGINS = CORS_ALLOWED_ORIGINS
```

Keep `DATABASES` / `CELERY_BROKER_URL` pointing at Compose hosts `db` / `redis`.

```bash
cd /opt/meelmate
docker compose up -d --build
docker compose exec api python manage.py migrate
# seed demo if you have a command; else createsuperuser
docker compose ps
curl -s http://127.0.0.1:8000/health/
```

**Note:** current `docker-compose.yml` is **api + db + redis only**. POS/Admin/KDS: run later (Node on host, or extra compose services). For print test, POS can stay on your Mac with `NEXT_PUBLIC_API_BASE=https://api.meelmate.in/api/v1`.

---

## 3) HTTPS reverse proxy (Caddy)

On server:

```bash
apt-get install -y debian-keyring debian-archive-keyring apt-transport-https curl
# or: snap install caddy  /  use official Caddy apt repo
```

`/etc/caddy/Caddyfile` example:

```caddy
api.meelmate.in {
    reverse_proxy 127.0.0.1:8000
}

# After you deploy frontends:
# pos.meelmate.in {
#     reverse_proxy 127.0.0.1:3000
# }
```

```bash
systemctl enable --now caddy
systemctl reload caddy
curl -sI https://api.meelmate.in/health/
```

---

## 4) Local print agent → remote API

On cafe Mac (`print-agent/macos/config.yaml` baked into the `.app`):

```yaml
api_base: https://api.meelmate.in/api/v1
tenant_slug: democafe
token: "<DRF token from login against that API>"
transport: usb
# ... usb ids unchanged
```

```bash
# get token against production API
curl -s -X POST https://api.meelmate.in/api/v1/auth/login/ \
  -H 'Content-Type: application/json' \
  -H 'X-Tenant-Slug: democafe' \
  -d '{"email":"owner@democafe.test","password":"pass12345"}'

# run agent (Python or binary)
cd print-agent && source .venv/bin/activate
python -m meelmate_print
# or: ./dist/meelmate-print/meelmate-print
```

Flow: POS (anywhere) creates jobs on server → Mac agent polls → USB prints.

---

## 5) Order of work (checklist)

1. [ ] Point DNS A records to `165.22.223.64`
2. [ ] Swap + Docker + UFW on droplet
3. [ ] rsync + `local_settings.py` hosts/CORS
4. [ ] `docker compose up` + migrate + health
5. [ ] Caddy TLS for `api.meelmate.in`
6. [ ] Point print-agent `api_base` to HTTPS API + USB
7. [ ] (Later) deploy POS/Admin behind Caddy; tighten firewall (drop public 8000)

**RAM warning**

`s-1vcpu-1gb` is tight. Swap required. Prefer API-only first; then POS/Admin/KDS via Node + Caddy — see `docs/v2/deploy/FRONTENDS.md`.

