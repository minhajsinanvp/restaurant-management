# Frontends on droplet (POS / Admin / KDS)

API already: `docker compose` → `:8000`  
Apps: Next.js on host (no Dockerfiles yet) → Caddy HTTPS

**URLs (recommended)**

| App | URL | Port |
|-----|-----|------|
| API | `https://api.meelmate.in` | 8000 |
| POS | `https://pos.meelmate.in` | 3000 |
| Admin | `https://admin.meelmate.in` | 3001 |
| Kitchen (KDS) | `https://kds.meelmate.in` | 3002 |

DNS A records for `api`, `pos`, `admin`, `kds` → `165.22.223.64` (same as `@`).

**1GB RAM:** keep 2G swap. Build **one** app at a time.

---

## 1) Node on server

```bash
curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
apt-get install -y nodejs
node -v   # v20.x
npm -v
```

## 2) Env + build (API URL baked in at build)

```bash
cd /home/meelmate/code

# POS
echo 'NEXT_PUBLIC_API_BASE=https://api.meelmate.in/api/v1' > pos/.env.production
cd pos && npm ci && npm run build && cd ..

# Admin
echo 'NEXT_PUBLIC_API_BASE=https://api.meelmate.in/api/v1' > admin/.env.production
cd admin && npm ci && npm run build && cd ..

# KDS
echo 'NEXT_PUBLIC_API_BASE=https://api.meelmate.in/api/v1' > kds/.env.production
cd kds && npm ci && npm run build && cd ..
```

If `npm ci` OOMs: `npm install` instead, or build on Mac and rsync `pos/.next` + `node_modules` (heavier).

## 3) Run with systemd (survive reboot)

`/etc/systemd/system/meelmate-pos.service`:

```ini
[Unit]
Description=MeelMate POS
After=network.target

[Service]
Type=simple
WorkingDirectory=/home/meelmate/code/pos
ExecStart=/usr/bin/npm run start
Restart=always
Environment=NODE_ENV=production
Environment=PORT=3000

[Install]
WantedBy=multi-user.target
```

Copy for admin (`WorkingDirectory=.../admin`, `PORT=3001`, name `meelmate-admin`) and kds (`.../kds`, `3002`, `meelmate-kds`).

```bash
systemctl daemon-reload
systemctl enable --now meelmate-pos meelmate-admin meelmate-kds
systemctl status meelmate-pos --no-pager
curl -sI http://127.0.0.1:3000 | head -3
curl -sI http://127.0.0.1:3001 | head -3
curl -sI http://127.0.0.1:3002 | head -3
```

## 4) Caddy (HTTPS)

```bash
apt-get install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | tee /etc/apt/sources.list.d/caddy-stable.list
apt-get update && apt-get install -y caddy
```

`/etc/caddy/Caddyfile`:

```caddy
api.meelmate.in {
	reverse_proxy 127.0.0.1:8000
}

pos.meelmate.in {
	reverse_proxy 127.0.0.1:3000
}

admin.meelmate.in {
	reverse_proxy 127.0.0.1:3001
}

kds.meelmate.in {
	reverse_proxy 127.0.0.1:3002
}

# optional apex → POS
meelmate.in, www.meelmate.in {
	redir https://pos.meelmate.in{uri}
}
```

```bash
ufw allow 80 && ufw allow 443
caddy validate --config /etc/caddy/Caddyfile
systemctl enable --now caddy
systemctl reload caddy
```

## 5) Django CORS (API container)

In `/home/meelmate/code/backend/config/local_settings.py` ensure:

```python
ALLOWED_HOSTS = [..., "api.meelmate.in", "pos.meelmate.in", ...]
CORS_ALLOWED_ORIGINS = [
    "https://pos.meelmate.in",
    "https://admin.meelmate.in",
    "https://kds.meelmate.in",
    "https://meelmate.in",
]
CSRF_TRUSTED_ORIGINS = CORS_ALLOWED_ORIGINS + ["https://api.meelmate.in"]
```

```bash
cd /home/meelmate/code && docker compose restart api
```

## Server restart cheat sheet

```bash
ssh meelmate
cd /home/meelmate/code

# API
docker compose restart api
# or after pull/build:
# git pull --ff-only origin staging
# docker compose up -d --build
# docker compose exec api python manage.py migrate

# Frontends
sudo systemctl restart meelmate-pos meelmate-admin meelmate-kds

# Proxy
sudo systemctl reload caddy

curl -sI https://api.meelmate.in/health/
```

More detail: `docs/v2/deploy/TEST_DROPLET.md` → **Server restart**.

## 6) Open in browser

- POS: https://pos.meelmate.in  
- Admin: https://admin.meelmate.in  
- Kitchen: https://kds.meelmate.in  

Print agent (Mac): `api_base: https://api.meelmate.in/api/v1`

## After `git pull` on staging

```bash
cd /home/meelmate/code && git pull --ff-only origin staging
docker compose up -d --build && docker compose exec api python manage.py migrate
# rebuild frontends only if UI changed:
cd pos && npm ci && npm run build && systemctl restart meelmate-pos
# same for admin / kds
```
