# Auth — MeelMate ERP V2

Shared login for POS / admin / KDS.

## Endpoints

- `POST /api/v1/auth/login/` — `{ username | email, password, device_name? }` + tenant via `X-Tenant-Slug` **or** Host `{slug}.meelmate.in` → `{ token, user }` (new token per device; other devices stay signed in). Suspended shop + valid credentials → 403 `tenant_suspended` (see `tenant-lifecycle.md`).
- `POST /api/v1/auth/logout/` — revokes **only the calling device's** token
- `POST /api/v1/auth/logout-all/` — revokes every token of the caller (all devices) → `{ logged_out: true, revoked: int }`
- `GET /api/v1/auth/me/` — `{ user, tenant, features, access }` (`access` in `tenant-lifecycle.md`)
- `POST /api/v1/auth/password/` — self-serve change password
- `GET /api/v1/auth/devices/` · `DELETE /api/v1/auth/devices/<id>/` — my signed-in devices (see below)
- `GET|DELETE /api/v1/staff/<user_id>/devices/` · `DELETE /api/v1/staff/<user_id>/devices/<id>/` — owner/manager view/revoke a staff member's devices
- `POST /api/v1/auth/handoff/` — signed-in staff → one-time handoff code (see below)
- `POST /api/v1/auth/handoff/redeem/` — **public**, throttled → `{ token, user }` (see below)

## Per-device tokens (session hardening)

Header unchanged: `Authorization: Token <key>` (40 hex chars). Model `core.AuthToken`
(`apps/core/models.py`), auth class `apps.core.authentication.ExpiringTokenAuthentication`.

```
AuthToken {
  id: UUID
  user → User (many tokens per user)
  digest: sha256(key) hex, unique      # the raw key is never stored; shown once at login
  key_prefix: first 8 chars            # support/admin only, never returned by the API
  device_label: str(128)               # login body `device_name`, else derived from User-Agent
  user_agent: str(256)
  created_at, last_used_at (nullable), expires_at (nullable = never)
}
```

Rules:

- **Login / handoff redeem / password change / ops preview** each mint a new token
  (`issue_token`). Other devices are untouched. `device_name` (optional, ≤ 128 chars, control
  chars stripped) labels the device; without it the label comes from the User-Agent
  (e.g. "Chrome on Android", "MeelMate app on Android"), else "Unknown device".
- **TTL:** `expires_at = created_at + AUTH_TOKEN_TTL_DAYS` (settings, default 30; `0`/`None` = no
  expiry). A token is expired when `expires_at <= now` **or** it is older than the *current* TTL
  (so lowering the setting takes effect at once). Expired → **401** `"Token expired. Please sign
  in again."` and the row is deleted. Not sliding: a token never outlives its TTL.
- **last_used_at** is written at most every `AUTH_TOKEN_TOUCH_SECONDS` (default 300) per token
  (single `UPDATE`, no write on most requests).
- **Cap:** at most `AUTH_TOKENS_MAX_PER_USER` (default 20) live tokens per user; minting one more
  revokes the least-recently-used.
- **Revocation:** logout → current token; logout-all → all; password change (self, owner reset,
  ops owner reset, Django admin) or **deactivating** a user → all tokens of that user
  (`User.save` hook, so every path is covered). Shop suspension does **not** revoke tokens.
- **Migration:** existing `rest_framework.authtoken` keys were copied into `AuthToken`
  (`core.0017`), so signed-in devices keep working with the same key. A legacy key that has no
  copy yet (e.g. minted by an old worker during a rolling deploy) is upgraded on first use. Every
  revocation also deletes the user's legacy rows. Legacy rows past the TTL are purged by the
  nightly task.
- Print-agent `PrintAgent <shop token>` and ops/superadmin tokens are unchanged (ops login uses
  the same `AuthToken`).

### My devices

```
GET /auth/devices/                       # auth: any signed-in staff (IsAuthenticatedUser)
200 → [{ id, device_label, created_at, last_used_at, expires_at, current: bool }]   # newest first, live only

DELETE /auth/devices/<id>/               # revoke one of my own devices (may be the current one)
200 → { revoked: true, current: bool } · 404 not_found (not mine / unknown)

POST /auth/logout-all/
200 → { logged_out: true, revoked: int }
```

### Staff devices (owner / manager)

```
GET    /staff/<user_id>/devices/                 # Cap.STAFF_MANAGE
DELETE /staff/<user_id>/devices/                 # revoke all → { revoked: int }
DELETE /staff/<user_id>/devices/<device_id>/     # revoke one → { revoked: true }
404 not_found (user not in this shop / device not that user's) · 403 role_forbidden
```

Hierarchy (same as staff password reset): owners manage everyone in the shop; managers manage
cashier / waiter / kitchen / staff only (not owners, not other managers). Audit:
`auth.logout_all`, `auth.device.revoked`, `staff.devices.revoked`.

## Change password (self-serve)

```
body: { current_password, new_password }   # new_password min 8
```

Rules:

- Auth required
- `current_password` must match
- `new_password` ≠ `current_password`
- Revokes **all** tokens of the user (every device), issues a **new** token for this device
- Response: `{ token, user }` — client must store new token

Owner reset of *other* users: `POST /staff/<id>/password/` (see `staff.md`).

## Session handoff (one-time code)

Moves a signed-in session to another surface (POS ↔ Admin, ops preview) or from the
apex `meelmate.in` login to `{slug}.meelmate.in`. **The auth token never goes in a URL.**
Replaces the old `#mmhandoff=<token>` fragment (login CSRF + token in history).

```
POST /auth/handoff/                       # auth: staff token + tenant (default IsTenantMember)
body: { surface: "pos"|"admin"|"kds", binding: str(16-128), branch_id?: uuid }
200 → { code, expires_in: 60 }
400 validation_error (bad surface / binding) · 403 role_forbidden (role may not use surface)

POST /auth/handoff/redeem/                # AllowAny, throttle scope `handoff_redeem` 20/min/IP
body: { code, surface, binding }          # tenant via X-Tenant-Slug or Host
200 → { token, user, surface, branch_id } # same token/user as /auth/login/
400 handoff_invalid "This sign-in link has expired. Please sign in."   (generic for all failures)
400 tenant_required · 429 throttled
```

Server rules (`apps/core/handoff.py`):

- `code = secrets.token_urlsafe(32)` (256 bits). Cache only (Redis in prod), key
  `mm:handoff:<sha256(code)>` → `{user_id, tenant_id, surface, sha256(binding), branch_id}`, TTL 60 s.
- Redeem **always consumes** the code first (`cache.get` + `cache.delete` return value — single use even
  under races), then checks tenant, surface, binding (constant-time), user still active and role still
  allowed. Any mismatch → generic 400; the code is burnt.
- Role per surface: `admin` → owner/manager; `kitchen` → `kds` only; others → `pos`/`kds`.
  Mirrored in web `lib/roles.ts::canUseSurface` and enforced again on arrival.
- `branch_id` is kept only if it belongs to the shop.
- Audit `auth.handoff.redeemed` (actor = user, payload `{surface}`).
- Ops preview (`ops-shop-preview.md`): body may include `handoff_binding`; response adds `handoff_code`
  (null without binding) for the cross-subdomain case.

Browser binding (login CSRF defence): before creating a code the source page sets cookie
`mm_handoff_bind=<random 192-bit hex>` (`Path=/; Max-Age=120; SameSite=Lax; Domain=.<base>` on
meelmate.in hosts, `Secure` on https) and sends it as `binding`. The target login page reads and clears
the cookie and sends it with the redeem. A code an attacker mints for their own account cannot be
redeemed in a victim's browser because the victim does not hold the attacker's nonce.

Client flow (`web/src/lib/handoff.ts`, `tenantHost.ts`, `surfaceHandoff.ts`):

1. Source: `createHandoffCode()` → navigate (new tab opened synchronously first, for popup blockers) to
   `<origin>/<surface>/login#mmcode=<code>&shop=<slug>` — fragment only, never the query string.
2. Target login page: `redeemHandoffArrival(surface)` strips the fragment with `history.replaceState`
   **before** any network call, redeems, checks `canUseSurface`, and only then stores the session.
3. Any failure → "Link expired, please sign in." on the login form. A legacy `#mmhandoff=` fragment is
   stripped and ignored.
4. **A handoff replaces the surface's existing session.** `applyHandoffSession` clears the stored
   slug/token/user/branch first (so an owner's session on this browser is fully replaced by the handed-off
   manager's, branch included), then hard-navigates (`location.replace`) so every shell/header re-reads the
   user. `redeemHandoffArrival` returns the same in-flight promise to repeat calls (StrictMode, or the POS/KDS
   effect re-running when the module gate resolves) — previously the second call saw "no code", found the old
   stored session and redirected with it, leaving the header showing the previous user.

## Out of this slice

- Email reset link, force-change-on-next-login flag, password history
