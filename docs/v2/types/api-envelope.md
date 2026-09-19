# API envelope — MeelMate ERP V2

Base path: `/api/v1/`

## Success

```json
{
  "ok": true,
  "data": {},
  "meta": {
    "request_id": "uuid-or-ulid"
  }
}
```

List responses may put pagination under `meta`:

```json
{
  "ok": true,
  "data": [],
  "meta": {
    "request_id": "...",
    "page": 1,
    "page_size": 25,
    "total": 100
  }
}
```

## Error

```json
{
  "ok": false,
  "error": {
    "code": "validation_error",
    "message": "Human-readable summary",
    "details": {}
  },
  "meta": {
    "request_id": "..."
  }
}
```

## Headers

- Request may send `X-Request-ID`; if missing, server generates one.
- Response always echoes `X-Request-ID`.
- Tenant resolution: `X-Tenant-Slug` header and/or `Host` subdomain (`{slug}.meelmate.in`). Host wins if both disagree. Reserved labels (`api`, `www`, `pos`, …) do not bind a tenant.

## Health

- `GET /health/` → `{ "ok": true, "data": { "service": "meelmate-api" }, "meta": { "request_id": "..." } }`
