# Trial onboarding checklist — MeelMate ERP V2

Activation checklist for new shops (trial or first days). No hardware required.

Feature key: none (always on for authenticated Admin; hide when dismissed / complete)

## Why

Empty Admin dumps owners into tables/menu with no guidance. A short checklist lifts first-sale activation.

## Steps (auto-detected)

| key | Title | Done when | Admin href |
|-----|--------|-----------|------------|
| `add_tables` | Add floor tables | ≥1 active table | `/tables` |
| `review_menu` | Menu has items | ≥1 active menu item (seed counts) | `/menu` |
| `shop_profile` | Add GSTIN, FSSAI & address for bills | shop profile `missing` is empty (INR shops only) | `/shop-profile` |
| `add_staff` | Invite a teammate | ≥1 user with role staff/manager (or cashier) | `/staff` |
| `add_stock` | Add a stock item | ≥1 stock item | `/inventory` |
| `first_sale` | Close first bill | ≥1 closed invoice | open POS |

`add_stock` is **optional** (does not block “complete”).

## API

```
GET  /api/v1/onboarding/
POST /api/v1/onboarding/dismiss/   # hide checklist (owner/manager)
POST /api/v1/onboarding/restore/   # show again
```

```
OnboardingStep {
  key: string
  title: string
  done: bool
  optional: bool
  href: string          # Admin path; first_sale may be empty (POS)
  hint: string
}

OnboardingStatus {
  show: bool            # !dismissed && (trial or incomplete required)
  dismissed: bool
  all_required_done: bool
  completed_required: int
  total_required: int
  trial_status: string  # tenant.status
  trial_ends_at: datetime | null
  days_left: int | null  # trial shops only (null once active, ops-admin.md § Yearly plan)
  steps: OnboardingStep[]
}
```

## Persistence

- `Tenant.onboarding_dismissed_at` — null = show (when eligible)
- No per-step rows — completion is live queries (cheap at shop scale)

## UI (Admin)

- `/admin` — setup checklist while incomplete (+ **Skip to dashboard**)
- `/admin/dashboard` — separate shop dashboard (KPI cards, top items, recent bills, low stock, quick links)
- After `all_required_done` or dismiss, `/admin` redirects to `/admin/dashboard`
- Nav: **Dashboard** → `/admin/dashboard` · **Setup** → `/admin`, shown only while setup is unfinished (hidden once `all_required_done` or `dismissed`; `web/src/lib/admin/setupNav.ts`, cached per shop for the page load)
- Dashboard data: `GET /reporting/day/` (today + 7-day) · `GET /billing/invoices/?status=closed` (recent)

## Out of this slice

- Email reminders day 10/13/14 (Celery)
- Signup self-serve (still provision via command / sales)
- Razorpay convert trial→paid
