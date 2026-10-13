# Auth — MeelMate ERP V2

Shared login for POS / admin / KDS.

## Endpoints

- `POST /api/v1/auth/login/` — `{ username | email, password }` + tenant via `X-Tenant-Slug` **or** Host `{slug}.meelmate.in` → `{ token, user }`
- `POST /api/v1/auth/logout/` — deletes caller token
- `GET /api/v1/auth/me/` — `{ user, tenant, features }`
- `POST /api/v1/auth/password/` — self-serve change password
- `POST /api/v1/auth/handoff/` — signed-in staff → one-time handoff code (see below)
- `POST /api/v1/auth/handoff/redeem/` — **public**, throttled → `{ token, user }` (see below)

## Change password (self-serve)

```
body: { current_password, new_password }   # new_password min 8
```

Rules:

- Auth required
- `current_password` must match
- `new_password` ≠ `current_password`
- Deletes all tokens for user, issues **new** token (other devices kicked)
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
