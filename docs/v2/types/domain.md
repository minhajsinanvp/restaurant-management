# Domain types — MeelMate ERP V2

Contracts before models. Field names map 1:1 to Django when coded.

## Money

```
Money {
  amount: Decimal          # never float
  currency_code: string    # ISO 4217, e.g. "INR" — never hardcode ₹
}
```

## Tenant

```
TenantStatus = "trial" | "active" | "expired" | "suspended"

Tenant {
  id: UUID
  slug: string             # subdomain key → {slug}.meelmate.in
  name: string
  status: TenantStatus
  plan_id: UUID | null
  timezone: string         # e.g. "Asia/Kolkata"
  currency_code: string    # default "INR"
  print_bill_on_close: bool  # enqueue PrintJob BILL on close (default true)
  print_kot_on_send: bool    # enqueue PrintJob KOT on kitchen send (default true)
  print_job_timeout_seconds: int  # auto-fail pending after N seconds (default 15)
  print_agent_token: string | null  # shop PrintAgent developer token (not staff DRF Token)
  print_agent_confirmed_at: datetime | null  # ops locked token after cafe app build
  trial_ends_at: datetime | null
  created_at: datetime
}
```

Branches (multi-location): see `docs/v2/types/branches.md`. Ops rows carry optional `branch_id`.

## Plan / PlanFeature

```
Plan {
  id: UUID
  code: string             # per-shop "shop_<slug>"; also "enterprise" (platform), legacy "pro_trial"
  name: string
  is_active: bool
}

PlanFeature {
  plan_id: UUID
  feature_key: string      # e.g. "billing.pos", "orders.kds", "hr.biometric"
  enabled: bool
}
```

Cafe shops use a **dedicated** Plan (`shop_<slug>`) so ops can enable/disable modules per tenant.
Presets, dependency cascade, and trial days: see `docs/v2/types/plan-modules.md`.
Ops: `GET /ops/modules/`, `POST /ops/tenants/` (`preset`, `features[]`, `trial_days`),
`GET|PATCH /ops/tenants/<id>/features/`, `PATCH /ops/tenants/<id>/` (`trial_days`),
`POST /ops/tenants/<id>/preview/` (open as shop user — see `ops-shop-preview.md`).

## User

```
UserRole = "owner" | "manager" | "cashier" | "waiter" | "kitchen" | "staff"

User {
  id: UUID
  tenant_id: UUID
  username: string         # Django USERNAME_FIELD: "{tenant.slug}__{login_name}"
  login_name: string       # shop-facing handle, unique per tenant (API: username)
  email: string            # optional; unique per tenant when set
  role: UserRole
  is_active: bool
  biometric_ref: string    # blank until device enroll — see biometric.md
  password_hash: string    # never expose in API
}
```

## TaxProfile (pluggable)

```
TaxProfile {
  id: UUID
  tenant_id: UUID
  code: string              # e.g. "gst_5"
  name: string
  rate_percent: Decimal     # combined GST %
  split_halves: bool        # CGST/SGST display on receipt
  is_default: bool
  is_active: bool
}
```

See `docs/v2/types/tax-profile.md`.

## TenantAware

Every tenant-scoped model includes `tenant_id` and is filtered by request tenant middleware.
