# Frontends — one Docker `web` app

API: `docker compose` → `:8000`  
UI: **one** Next.js container `web` → `:3000`

## URLs

| Who | Path / host |
|-----|-------------|
| Hub | `https://meelmate.in/` — enquiry form + link to shop admin login |
| Public shop admin login | `https://meelmate.in/admin/login` (shop code + credentials) |
| Public POS login (shop code) | `https://meelmate.in/pos/login` |
| Public KDS login (shop code) | `https://meelmate.in/kds/login` |
| Cafe POS / KDS / admin | `https://{slug}.meelmate.in/pos` · `/kds` · `/admin` |
| MeelMate staff | `https://meelmate.in/superadmin/login` (not linked from hub) |
| API | `https://api.meelmate.in` |

On a cafe host (`{slug}.meelmate.in`), login is username + password only (slug from Host).  
Apex public logins still ask for shop code, then hand off into the cafe origin.

Reserved labels (not cafe slugs): `www`, `api`, `pos`, `admin`, `kds`, `superadmin`, `platform`, …

## Docker

From repo root (laptop API at `:8000`):

```bash
docker compose up -d --build web
```

Droplet (bake production API URL + tenant base):

```bash
cd /home/meelmate/code
export NEXT_PUBLIC_API_BASE=https://api.meelmate.in/api/v1
export NEXT_PUBLIC_TENANT_BASE_DOMAIN=meelmate.in
docker compose up -d --build web
```

Stop the old systemd units if they still run:

```bash
systemctl disable --now meelmate-pos meelmate-admin meelmate-kds
```

## DNS

Point wildcard `*.meelmate.in` (A/AAAA) at the same droplet as `meelmate.in`.

## Caddy

```caddy
api.meelmate.in {
	reverse_proxy 127.0.0.1:8000
}

meelmate.in, www.meelmate.in {
	reverse_proxy 127.0.0.1:3000
}

*.meelmate.in {
	reverse_proxy 127.0.0.1:3000
}
```

**TLS:** a true wildcard cert needs Let’s Encrypt **DNS-01**. Alternatively Caddy on-demand TLS (HTTP-01) per `{slug}.meelmate.in` works if the wildcard A record exists.

```bash
caddy validate --config /etc/caddy/Caddyfile
systemctl reload caddy
```

## CORS / Django

Server `local_settings.py` (see `local_settings.docker.server.example.py`):

- `ALLOWED_HOSTS` includes `.meelmate.in`
- `CORS_ALLOWED_ORIGIN_REGEXES` allows `https://*.meelmate.in`
- `TENANT_BASE_DOMAIN = "meelmate.in"`

API calls still send `X-Tenant-Slug` (API Host is `api.meelmate.in`). Host-based tenant resolution applies when the API is reached under a cafe host (tests / future same-origin).

## Local without Docker UI

```bash
cd web
cp .env.local.example .env.local
npm install
npm run dev
```

http://127.0.0.1:3000 — shop code field stays visible (no subdomain).
