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
- Tenant resolution (Sprint 1): `X-Tenant-Slug` header and/or `Host` subdomain.

## Health

- `GET /health/` → `{ "ok": true, "data": { "service": "meelmate-api" }, "meta": { "request_id": "..." } }`
