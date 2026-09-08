# Staff users — MeelMate ERP V2

Shop owner/manager creates login accounts for POS / KDS / admin.

Feature key: `core.staff`

## StaffUser (API shape)

```
UserRole = "owner" | "manager" | "cashier" | "waiter" | "kitchen" | "staff"

StaffUser {
  id: UUID
  email: string
  role: UserRole
  is_active: bool
  date_joined: datetime
}
```

Login still uses shop code + email + password (`username = "{slug}__{email}"`).

## Rules (slice 1)

- List / create: auth required; caller role `owner` or `manager`
- Create body: `{ email, password, role }`
- Allowed create roles: `waiter` | `kitchen` | `cashier` | `staff`  
  - `manager` only if caller is `owner`
  - never create `owner` via this API
- Deactivate / reactivate: same auth; cannot deactivate self
- Set password: owner/manager; body `{ password }` (min 8); cannot set own; manager cannot reset owner/manager; deletes existing auth tokens

## API

- `GET /api/v1/staff/`
- `POST /api/v1/staff/`
- `POST /api/v1/staff/<id>/active/` — `{ is_active: bool }`
- `POST /api/v1/staff/<id>/password/` — `{ password }`

## UI

Admin `/staff` — list + create form + activate toggle + reset password

## Out of this slice

- Password reset email, PIN login, biometric link, invite links
- Self-serve change-password lives in `auth.md` (`POST /auth/password/`)
