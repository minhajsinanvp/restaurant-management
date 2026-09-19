# Platform ops (superadmin) — MeelMate ERP V2

Danvelo staff create trial shops and hand owners a login. Not Django admin. Not shop admin.

## Who

`User.is_superuser` (typically `createsuperuser` on any tenant). Shop owners stay `is_staff` only.

## Client

Shop admin app (`web/`) routes:

- `/superadmin/login` — username + password (no shop code)
- `/superadmin` — create shop + list trials

Session keys (separate from shop admin):

```
meelmate.ops.token
meelmate.ops.user
```

## API (no X-Tenant-Slug)

- `POST /api/v1/ops/login/` `{ username | email, password }` → `{ token, user }`
- `GET  /api/v1/ops/tenants/` — shops (excludes platform slug `danvelo` if present)
- `POST /api/v1/ops/tenants/` — provision 14-day trial + owner
- `POST /api/v1/ops/tenants/<id>/owner-password/` `{ password }` — reset owner login

Create body:

```
{ slug, name, owner_email, password? }
```

If `password` omitted, server generates one. Response includes plaintext **once**:

```
{
  tenant: Tenant,
  owner: { email, role },
  login: { shop_code, email, password }
}
```

List row: tenant fields + `owner_email` + `days_left`.

## Owner trial login

Shop admin `/login` with shop code + owner email + password (existing `/auth/login/`).
Query `?slug=&email=` prefills the form.

## Bootstrap

`manage.py bootstrap_ops_admin --username meelmate --password '…'`
Internal email defaults to `meelmate@danvelo.test`.

## Out of this slice

- Self-serve public signup, Razorpay convert, email invite
