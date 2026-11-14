# POS role permissions — MeelMate ERP V2

Who may call which shop API. Source of truth in code: **`backend/apps/core/roles.py`**
(`ROLE_MATRIX`, `Cap`). Views only reference capabilities through
`apps.core.permissions.tenant_permission(read=Cap.X, write=Cap.Y)` (`read` = GET/HEAD/OPTIONS,
`write` = POST/PUT/PATCH/DELETE). Unknown capability → denied (fail closed).

## Layer 1 — tenant membership (every non-public endpoint)

`IsTenantMember` (the REST_FRAMEWORK default permission) requires:

1. Shop resolved from Host `{slug}.meelmate.in` or `X-Tenant-Slug` — else `400 tenant_required`.
2. `Authorization: Token <key>` of an **active staff `User`** — else `401 not_authenticated` /
   `authentication_failed` (expired tokens: `Token expired…`, token deleted).
3. Not the print agent — else `403 staff_required`.
4. `user.tenant_id == request.tenant.id` — else `403 tenant_mismatch`. A platform superuser is
   not a member of cafe shops (ops uses `ops/tenants/<id>/preview/` to get a shop user token).

Role denied → `403 role_forbidden`. Waiter billing flag → `403 bill_forbidden`.

### Public allowlist (anonymous)

`PUBLIC_ENDPOINTS` in `apps/core/permissions.py` — enforced by
`apps/core/tests/test_tenant_isolation.py`:

| URL name | Path | Throttle (per IP) |
|---|---|---|
| health | `GET /health/` | — |
| health-ready | `GET /health/ready/` (DB + Redis + migrations; 503 when not ready) | — |
| auth-login | `POST /api/v1/auth/login/` | 10/min |
| ops-login | `POST /api/v1/ops/login/` | 10/min |
| public-shop-resolve | `GET /api/v1/public/shops/<slug>/` | — |
| public-enquiry-create | `POST /api/v1/public/enquiries/` | 5/min |

`GET /api/v1/tenant/me/` is **not** public any more (call it after login with the token).

### Other principals

- **Ops / superadmin** (`/api/v1/ops/*`): `IsPlatformSuperuser` (active Django superuser token). Shop users → 403.
- **Print agent** (`Authorization: PrintAgent <tenant.print_agent_token>`): accepted ONLY by
  `GET /print-jobs/`, `POST /print-jobs/<id>/ack/`, `POST /print-jobs/agent/heartbeat/`, and only
  for its own shop. Everywhere else the scheme is ignored (→ 401).
- `auth/me`, `auth/logout`, `auth/password`: any active staff user; if a shop is resolved it must be theirs.

## Layer 2 — role matrix

Roles: `owner`, `manager`, `cashier`, `waiter`, `kitchen`, `staff`.

| Capability | owner | manager | cashier | waiter | kitchen | staff | Endpoints |
|---|:-:|:-:|:-:|:-:|:-:|:-:|---|
| member (any) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | `tenant/me`, `tenant/settings` GET, `onboarding/` GET, `shifts/*` (own), branches GET, tax-profiles GET, print settings GET |
| menu.read | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | `catalog/*` GET |
| floor.read | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | `tables/`, `tables/floor/` GET |
| catalog.write | ✓ | ✓ | | | | | categories / items / variants / images write |
| inventory.read / .write | ✓ | ✓ | | | | | all `inventory/*` (stock, adjust, recipes, suppliers, POs, receive, transfer, waste, low-stock) |
| tax.write | ✓ | ✓ | | | | | tax-profiles write |
| staff.manage | ✓ | ✓ | | | | | `staff/*` (manager limits in `staff_services`) |
| branch.write | ✓ | ✓ | | | | | branches write |
| table.configure | ✓ | ✓ | | | | | `tables/` POST, `tables/<id>/` PATCH/DELETE |
| shop_settings.write | ✓ | ✓ | | | | | `tenant/settings/` PATCH |
| print_settings.write | ✓ | ✓ | | | | | `print-jobs/settings/` PATCH |
| onboarding.write | ✓ | ✓ | | | | | onboarding dismiss/restore |
| reporting.read | ✓ | ✓ | | | | | `reporting/*` |
| shifts.read_all | ✓ | ✓ | | | | | `shifts/?mine=0` |
| orders.read / .write | ✓ | ✓ | ✓ | ✓ | | | `orders/*` (create, lines, quantity, seat, void, send-kitchen, cancel, bill) |
| table.operate | ✓ | ✓ | ✓ | ✓ | | | `tables/<id>/status/` |
| reservations | ✓ | ✓ | ✓ | ✓ | | | `tables/reservations/*` |
| print_jobs | ✓ | ✓ | ✓ | ✓ | | | print-jobs list/retry/agents (staff side) |
| sync.write | ✓ | ✓ | ✓ | ✓ | | | `sync/transactions/` |
| kds.read / kds.bump | ✓ | ✓ | ✓ | ✓ | ✓ | | `orders/kds/`, `orders/lines/<id>/status/` |
| billing.read | ✓ | ✓ | ✓ | ✓ | | | invoice detail/receipt, credit-note receipt |
| billing.history | ✓ | ✓ | ✓ | | | | bill history `GET /billing/invoices/`, credit-note list/detail (credit-notes.md) |
| billing.refund | ✓ | ✓ | ✓ | | | | issue a credit note / refund (+ `Approval.REFUND` for cashier) |
| billing.write | ✓ | ✓ | ✓ | ✓* | | | invoice create, add line, payments, pricing (discount / service charge), close, discard (PIN when printed — audited), reprint (+ `Approval.REPRINT`), `orders/<id>/bill/` |

| expenses.write | ✓ | ✓ | ✓ | ✓* | | | book / list / cancel own expenses (expenses.md) |
| expenses.manage | ✓ | ✓ | | | | | expense types, everyone's entries, expenses report + CSV |
| expenses.salary | ✓ | | | | | | salary vouchers, salary sheet, salary in totals (owner only) |

\* waiter only while `Tenant.waiters_can_bill` is true (below).

Kitchen = KDS read + bump + menu/floor reads only. `staff` = reads + own shifts only.
Line void and bill discount are floor/billing actions for now; a manager PIN for them is Phase 1.

## Waiter billing flag

```
Tenant.waiters_can_bill: bool   # default True
```

When **False**, waiters keep order actions but get `403 bill_forbidden` on: `POST /orders/<id>/bill/`,
`POST /billing/invoices/` and `…/lines/`, `…/payments/`, `…/pricing/`, `…/close/`, `…/discard/`.
`apps/core/billing_permissions.user_can_create_bills` combines the matrix with this flag; kitchen,
staff, the print agent and users of another shop never bill.

- `GET /api/v1/tenant/me/` → includes `waiters_can_bill`
- `GET /api/v1/tenant/settings/` → `{ waiters_can_bill }` (any member)
- `PATCH /api/v1/tenant/settings/` → `{ waiters_can_bill: bool }` (owner/manager)

Admin UI: `/admin/staff` → “Waiters can create bills”. Web POS ticket + mobile ticket hide Bill / Pay
when the signed-in user is a waiter and the flag is off.

## Tokens

- Staff tokens expire after `AUTH_TOKEN_TTL_DAYS` (default 30, `0` = never). Expired → 401, token
  deleted; next login issues a new one. One token per user (shared by that user's devices).
- Logout / password change / owner password reset delete the user's token.
