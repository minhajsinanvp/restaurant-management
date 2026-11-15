# Staff users — MeelMate ERP V2

Shop owner/manager creates login accounts for POS / KDS / admin.

Plan module: `core.staff` (plan-modules.md, switch since 2026-10-29; existing logins keep working
when it is off).

## StaffUser (API shape)

```
UserRole = "owner" | "manager" | "cashier" | "waiter" | "kitchen" | "staff"

StaffUser {
  id: UUID
  username: string        # shop-facing handle (cashier, ramu)
  email: string           # optional
  role: UserRole
  is_active: bool
  date_joined: datetime
}
```

Login uses shop code + **username** + password. Email still works if set. Django `USERNAME_FIELD` remains `{slug}__{login_name}`.

## Rules (slice 1)

- List / create: auth required; caller role `owner` or `manager`
- Create body: `{ username, password, role, email? }`
- Allowed create roles: `waiter` | `kitchen` | `cashier` | `staff`  
  - `manager` only if caller is `owner`
  - never create `owner` via this API
- Deactivate / reactivate: same auth; cannot deactivate self
- Set password: owner/manager; body `{ password }` (min 8); cannot set own; manager cannot reset owner/manager; deletes existing auth tokens
- Edit (2026-10-30): owner/manager; body `{ username?, role? }` (send at least one)
  - `username` renames the **sign-in name** (`login_name`, same rules as create: lowercase
    letters, numbers, `. _ -`; unique in the shop). Staff sign in with the new name; bills
    already printed keep the old name, reports show the new one (they read it live).
  - `role` follows the create rules: never `owner`; `manager` only if caller is `owner`;
    `kitchen` only with the Kitchen screen on (only checked when the role changes to kitchen)
  - Cannot edit own login or an `owner`; manager cannot edit another `manager`
  - A role change signs the person out on every device (new screens / rights on next sign-in);
    a rename alone keeps them signed in
  - 400 `staff_error` with a plain message; audit `staff.update` with before / after

## API

- `GET /api/v1/staff/`
- `POST /api/v1/staff/`
- `POST /api/v1/staff/<id>/active/` — `{ is_active: bool }`
- `POST /api/v1/staff/<id>/password/` — `{ password }`
- `PATCH /api/v1/staff/<id>/` — `{ username?, role? }` → `StaffUser`

## Staff with no login (2026-11-15, payroll.md step 1)

Cooks, cleaners and helpers who never use the app. For **every shop** (part of `core.staff`,
not the Payroll module).

```
StaffUser += {
  full_name: string     # "" for older staff; 0..80
  phone: string         # "" ; digits, spaces, +, - ; 0..20
  job_title: string     # "" ; free text 0..40 (web offers Cook, Cleaner, Helper, Driver, Waiter)
  can_sign_in: bool     # default true
  display_name: string  # full_name or username
}
```

- `User.full_name`, `phone`, `job_title` (CharField, default "", `db_default=""`) and
  `can_sign_in` (BooleanField default True, `db_default=True`).
- **Create without login**: `POST /api/v1/staff/ { can_sign_in: false, full_name, phone?,
  job_title? }` (owner / manager). `full_name` required (2..80). No username / password / role:
  role is `staff`, `login_name` is made from the name (`normalize_login_name`, `-2`, `-3`… when
  taken), password unusable. Audit `staff.create` with `{ can_sign_in: false }`.
- **Create with login** unchanged; it also accepts `full_name`, `phone`, `job_title`.
- **Edit**: `PATCH /staff/<id>/` also takes `full_name`, `phone`, `job_title` (same who-can rules;
  audit `staff.update` before / after). `username` / `role` on a no-login person → 400
  `staff_error` "Give a login first".
- **Give / remove login**: `POST /api/v1/staff/<id>/sign-in/`
  - `{ can_sign_in: true, username, password, role }` → validated like create (password min 8,
    role rules, unique username) → sign-in name, password and role set.
  - `{ can_sign_in: false }` → password made unusable, every token revoked, role kept.
    Not for self, an owner, or (by a manager) a manager.
  - → `StaffUser`; audit `staff.sign_in.update { can_sign_in, username?, role? }`.
- Sign-in (`/auth/login/`) and Set password refuse `can_sign_in=false` people (login: 401
  `auth_failed` as for a wrong password; set password: 400 `staff_error` "Give a login first").
- No-login staff appear in Admin › Staff, the attendance machine's staff picker, Attendance,
  Expenses (salary staff) and Payroll; never in POS / KDS staff pickers that need a login.
- Names shown on vouchers, salary sheets and payroll use `display_name`.

## UI

Admin `/staff` — list + create form; each card: on/off · Edit (pencil → drawer with sign-in
name + role) · Set password (password-box icon). Add staff has a **Can sign in** switch: off shows
only Name, Phone, Job. Cards show the name (full name, else sign-in name), job, and a **No login**
pill; Edit also changes Name / Phone / Job; **Give login** / **Remove login** in the card menu.

## POS billing permission

Shop setting `Tenant.waiters_can_bill` (default **true**). See `pos-permissions.md`.
Toggle in Admin → Staff → POS permissions.

## Out of this slice

- Password reset email, PIN login, biometric link, invite links
- Self-serve change-password lives in `auth.md` (`POST /auth/password/`)
- Per-user bill permission (only role-level waiter toggle for now)
