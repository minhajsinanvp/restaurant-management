# Shop enquiry — unknown subdomain leads

When someone opens `{slug}.meelmate.in` and no shop exists for that slug, show an
enquiry form instead of login. Ops reviews leads under Superadmin → Enquiries.

## Model

```
EnquiryStatus = "new" | "contacted" | "converted" | "closed"

ShopEnquiry {
  id: UUID
  requested_slug: string     # subdomain they hit (or requested)
  business_name: string
  contact_name: string
  phone: string
  email: string              # optional
  message: string            # optional
  source_path: string        # e.g. /admin/login
  status: EnquiryStatus
  created_at: datetime
  updated_at: datetime
}
```

Platform-scoped (no `tenant_id`). Not tied to a shop until ops converts.

## Public API (AllowAny, no X-Tenant-Slug required)

- `GET /api/v1/public/shops/<slug>/`
  → `{ exists: bool, slug: string, name: string | null }`
  - `name` only when `exists`
  - reserved / invalid slug → `exists: false`

- `POST /api/v1/public/enquiries/`
  ```
  {
    requested_slug: string,
    business_name: string,
    contact_name: string,
    phone: string,
    email?: string,
    message?: string,
    source_path?: string
  }
  ```
  → created enquiry (no secrets). Rejects if slug already has a live shop.

## Ops API (IsPlatformSuperuser)

- `GET /api/v1/ops/enquiries/` — newest first
- `PATCH /api/v1/ops/enquiries/<id>/` `{ status }`

## Client behaviour

**Apex hub (`meelmate.in` / `/`):**

1. Show shop **enquiry** form (visitor picks desired `requested_slug`)
2. “Already have a shop?” → `/admin/login` (shop code + admin username/password)
3. Do **not** show POS / KDS / Admin / Superadmin launcher cards

**Cafe host (`tenantSlugFromHost()` set):**

1. Call `GET /public/shops/<slug>/`
2. If `exists` → normal login for that app
3. If not → enquiry form (prefill `requested_slug`); do not show password login

## UI

- Hub `/` — enquiry + shop-admin login link
- Admin / POS / KDS login routes on unknown host — enquiry
- Superadmin `/superadmin` — “New shop enquiries” panel + status updates (not linked from hub)