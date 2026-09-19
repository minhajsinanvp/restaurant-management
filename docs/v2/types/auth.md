# Auth — MeelMate ERP V2

Shared login for POS / admin / KDS.

## Endpoints

- `POST /api/v1/auth/login/` — `{ username | email, password }` + tenant via `X-Tenant-Slug` **or** Host `{slug}.meelmate.in` → `{ token, user }`
- `POST /api/v1/auth/logout/` — deletes caller token
- `GET /api/v1/auth/me/` — `{ user, tenant, features }`
- `POST /api/v1/auth/password/` — self-serve change password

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

## Out of this slice

- Email reset link, force-change-on-next-login flag, password history
