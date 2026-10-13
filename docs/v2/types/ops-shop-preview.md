# Ops shop preview — MeelMate ERP V2

Superadmin can open a cafe as a real shop user (admin / POS / KDS) without
knowing the password. Used to verify modules, layout, and staff workflows.

## API

`POST /ops/tenants/<id>/preview/` — platform superuser only.

```
Body {
  surface: "admin" | "pos" | "kds"   # default admin
  role?: UserRole                   # optional pin to a staff role
  handoff_binding?: string          # browser nonce (auth.md § Session handoff)
}

PreviewSession {
  surface: string
  path: string            # /admin/login | /pos/login | /kds/login
  slug: string
  token: string           # auth token for the chosen shop user
  handoff_code: string | null   # one-time 60 s code for <cafe>/<path>#mmcode=; null w/o binding
  user: StaffUser
  as_role: UserRole
  as_username: string
  subdomain / domain / url
}
```

### Role pick (when `role` omitted)

| Surface | Prefer first match |
|---------|--------------------|
| admin | owner → manager |
| pos | cashier → waiter → owner → manager |
| kds | kitchen → owner → manager |

If no matching active user: `404` — load Kerala demo or create staff.

## UI

Shop detail (`/superadmin/shops/[id]`): **Preview admin / POS / KDS** issues the
session and opens it in a **new tab** (cafe subdomain via one-time `#mmcode=`
handoff — never the token in the URL — or same-origin local). Superadmin stays on the shop detail page.

## Notes

- Token is the shop user’s normal DRF token (not a separate impersonation type).
- Does not change the owner password.
- Module gates still apply (e.g. POS preview fails closed if `billing.pos` off).
