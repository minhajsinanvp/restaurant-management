# Frontends — one Docker `web` app

API: `docker compose` → `:8000`  
UI: **one** Next.js container `web` → `:3000`

## URLs

| Who | Path |
|-----|------|
| Hub | `https://meelmate.in/` |
| Shop POS | `https://meelmate.in/pos/login` |
| Kitchen | `https://meelmate.in/kds/login` |
| Shop admin | `https://meelmate.in/admin/login` |
| MeelMate staff | `https://meelmate.in/superadmin/login` |
| API | `https://api.meelmate.in` |

Old hosts `pos.` / `admin.` / `kds.` should redirect into these paths.

## Docker

From repo root (laptop API at `:8000`):

```bash
docker compose up -d --build web
```

Droplet (bake production API URL):

```bash
cd /home/meelmate/code
export NEXT_PUBLIC_API_BASE=https://api.meelmate.in/api/v1
docker compose up -d --build web
```

Stop the old systemd units if they still run:

```bash
systemctl disable --now meelmate-pos meelmate-admin meelmate-kds
```

## Caddy

```caddy
api.meelmate.in {
	reverse_proxy 127.0.0.1:8000
}

meelmate.in, www.meelmate.in {
	reverse_proxy 127.0.0.1:3000
}

pos.meelmate.in {
	redir https://meelmate.in/pos{uri}
}

admin.meelmate.in {
	redir https://meelmate.in/admin{uri}
}

kds.meelmate.in {
	redir https://meelmate.in/kds{uri}
}
```

```bash
caddy validate --config /etc/caddy/Caddyfile
systemctl reload caddy
```

## CORS

`CORS_ALLOWED_ORIGINS` must include `https://meelmate.in` and `https://www.meelmate.in`.

## Local without Docker UI

```bash
cd web
cp .env.local.example .env.local
npm install
npm run dev
```

http://127.0.0.1:3000
