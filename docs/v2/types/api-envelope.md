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

## Lists and pagination

`data` of a list endpoint is **always a plain array** (web and the React Native app rely on
it). Pagination is opt-in and lives in `meta.pagination`:

```
GET /api/v1/orders/?limit=50&offset=100
```

```json
{
  "ok": true,
  "data": [ ... up to 50 rows ... ],
  "meta": {
    "request_id": "...",
    "pagination": { "limit": 50, "offset": 100, "count": 1234, "next_offset": 150 }
  }
}
```

- `limit`: 1–200 (larger values are clamped to **200**; `0` or empty = the endpoint default).
  `offset`: ≥ 0. Non-integer or negative → 400 `validation_error`.
- Sending `limit` **or** `offset` opts in. `count` is the total after filters; `next_offset` is
  `null` on the last page. Rows keep the endpoint's normal order (newest first for histories).
- Helper: `apps.core.pagination.paginate(qs, request.query_params, cap=...)`.

Without `limit`/`offset` the response shape is unchanged. Endpoints whose rows grow without bound
apply a **server cap** (newest N rows) and also return `meta.pagination` so a client can see it
was truncated (`next_offset` not null):

| Endpoint | Cap without params | Notes |
|---|---|---|
| `GET /billing/invoices/` | 50 | also keeps top-level `meta.count/limit/offset/next_offset` (bills history, `lib/bills.ts`) |
| `GET /orders/` | 200 | **no cap with `active=1`** (open tickets are bounded; POS floor uses it) |
| `GET /inventory/movements/` | 100 | max was 500 → now 200 |
| `GET /inventory/waste/` | 100 | max was 500 → now 200; waste `meta.count/total_cost/by_category` summarise the returned rows |
| `GET /inventory/receives/` · `purchase-orders/` · `transfers/` | 50 | |
| `GET /audit/logs/` | 50 | legacy `page`/`page_size` still work and keep `meta.page/page_size/total/actions` |
| `GET /shifts/` | 100 | |

Bounded master data (menu, categories, stock items, low-stock, recipes, suppliers, staff,
branches, tax profiles, tables, devices) is not capped and ignores `limit`/`offset`.
Not yet paginated (other owners): `/billing/credit-notes/`, `/cashdesk/z-reports/`,
`/print-jobs/`.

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

Common error codes (non-exhaustive): `validation_error` (400), `tenant_required` (400),
`not_authenticated` / `authentication_failed` (401), `tenant_mismatch`, `role_forbidden`,
`staff_required`, `manager_approval_required` (403), **`tenant_suspended`** (403, shop suspended)
and **`subscription_expired`** (403, trial/subscription ended → read-only; see
`tenant-lifecycle.md`), `not_found` (404), `throttled` (429).

### Shop lifecycle codes (403)

Checked right after shop membership (a foreign token is still `tenant_mismatch`). Neither code
means the session is invalid: clients show the message / renew banner and **do not sign out**;
an offline outbox keeps the queued write for replay after renewal. Full rules:
`tenant-lifecycle.md`; code: `apps/core/lifecycle.py`.

| `error.code` | When | Still allowed |
|---|---|---|
| `tenant_suspended` | `Tenant.status = suspended` | `POST /auth/logout/`, `POST /auth/logout-all/`, `GET /auth/me/` (`access.mode = "suspended"`). `POST /auth/login/` and `/auth/handoff/redeem/` with valid credentials return this code and issue no token. |
| `subscription_expired` | `status = expired`, or `trial` with `trial_ends_at` passed (read-only mode) | every `GET`/`HEAD`/`OPTIONS`, login, plus these writes: `POST /auth/logout/`, `/auth/logout-all/`, `/auth/password/`, `/auth/handoff/`, `/auth/manager-approval/`; `DELETE /auth/devices/<id>/`, `/staff/<id>/devices/[<device_id>/]`; `POST /cashdesk/sessions/current/close/` (day close / Z); `POST /shifts/clock-out/`; `POST /billing/invoices/<id>/receipt/print/`, `/billing/invoices/<id>/reprint/`, `/billing/credit-notes/<id>/reprint/`; `POST /print-jobs/<id>/ack/`, `/print-jobs/agent/heartbeat/`, `/print-jobs/<id>/retry/`, `/print-jobs/retry/`, `/print-jobs/drawer/open/` |

`GET /auth/me/` → `access {mode: "full"|"read_only"|"suspended", reason, trial_ends_at}` tells a
client the state without a failing call. Ops/superadmin endpoints are never affected.

## Headers

- Request may send `X-Request-ID`; if missing, server generates one.
- Response always echoes `X-Request-ID`.
- Tenant resolution: `X-Tenant-Slug` header and/or `Host` subdomain (`{slug}.meelmate.in`). Host wins if both disagree. Reserved labels (`api`, `www`, `pos`, …) do not bind a tenant.

## Health

Both are public (no token, no tenant), never redirected to HTTPS (container healthchecks use
plain `http://127.0.0.1:8000`), and never cached.

- `GET /health/` — **liveness**. No DB / Redis access; 200 while gunicorn answers.
  `{ "ok": true, "data": { "service": "meelmate-api", "product": "MeelMate" }, "meta": { "request_id": "..." } }`
  Used by the compose `api` healthcheck, CI smoke and `web/e2e` global setup.
- `GET /health/ready/` — **readiness** (what uptime monitors / the status page poll).
  Checks `database` (`SELECT 1`), `redis` (PING on the Celery broker URL) and `migrations`
  (no unapplied migrations; a clean result is cached per process). Each check reports
  `status` (`ok` · `error` · `skipped`) and `ms`. Errors never include hostnames, DSNs or
  exception text (those go to the server log / Sentry).
  - 200 `{ "ok": true, "data": { "status": "ok", "release": "<sha or null>", "checks": { "database": { "status": "ok", "ms": 0.8 }, "redis": { "status": "ok", "ms": 0.4 }, "migrations": { "status": "ok", "ms": 0.0 } } }, "meta": { "request_id": "..." } }`
  - 503 `{ "ok": false, "error": { "code": "not_ready", "message": "Service not ready", "details": { "status": "error", "release": ..., "checks": { ..., "migrations": { "status": "error", "ms": 12.3, "pending": 2 } } } }, "meta": { ... } }`
  - `redis` is `skipped` when the broker URL is not `redis://` / `rediss://`.
