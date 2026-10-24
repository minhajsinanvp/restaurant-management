# Platform ops (superadmin) — MeelMate ERP V2

MeelMate staff create trial shops and hand owners a login. Not Django admin. Not shop admin.

## Who

`User.is_superuser` (typically `createsuperuser` on any tenant). Shop owners stay `is_staff` only.

## Client

Shop admin app (`web/`) routes:

- `/superadmin/login` — username + password (no shop code)
- `/superadmin` — create shop + list trials + **new shop enquiries**
- `/superadmin/printer` — Create / Copy / Rotate print-agent tokens per shop (ops only)

Session keys (separate from shop admin):

```
meelmate.ops.token
meelmate.ops.user
```

## API (no X-Tenant-Slug)

- `POST /api/v1/ops/login/` `{ username | email, password }` → `{ token, user }`
- `GET  /api/v1/ops/tenants/` — shops (excludes platform slugs)
- `POST /api/v1/ops/tenants/` — 14-day trial + owner + default branch + tax profiles. Menu, tables, stock and staff start **empty**; `seed_demo: true` also loads the **Kerala demo pack** (categories, menu + portion prices + images, recipes → stock, tables, stock, demo staff). Opt-in since 2026-10-18 (was always on).
- `POST /api/v1/ops/tenants/<id>/seed/` — load/refresh demo on an existing shop (idempotent; re-activates cleared pack)
- `POST /api/v1/ops/tenants/<id>/clear-demo/` — soft-clear demo pack (menu, categories, recipes, tables, stock, demo staff; owner kept)
- `POST /api/v1/ops/tenants/<id>/owner-password/` `{ password }` — reset owner login
- `POST /api/v1/ops/tenants/<id>/print-agent-token/` `{ action?: "create"|"rotate"|"confirm"|"republish", rotate?: bool }`
  - **create** — mint/show token (default)
  - **confirm** — lock after cafe Mac app built (rotate blocked; copy still ok)
  - **republish** — unlock (modal warn: old app breaks until rebuild)
  - **rotate** — new token (fails if confirmed)
- `GET /api/v1/ops/enquiries/` — leads from unknown cafe subdomains (`shop-enquiry.md`)
- `PATCH /api/v1/ops/enquiries/<id>/` `{ status }` — `new` | `contacted` | `converted` | `closed`
CLI: `python manage.py seed_kerala_shop --slug big-day-cafe`  
Clear: `python manage.py seed_kerala_shop --slug big-day-cafe --clear`

Demo staff (shops with the demo pack loaded): password `pass12345` — usernames `cashier`, `kitchen`, `waiter`.

Create body:

```
{ slug, name, owner_username, owner_email?, password?, preset?, features?, trial_days?, seed_demo?: bool = false }
```

`owner_email` is optional (blank OK). Login uses username + password.

If `password` omitted, server generates a shop-based password:
alternating case from slug, with **2–3 specials woven in** (`@ # ! $ % * &`),
then 4 digits (e.g. `codesap-cafe` → `Co@De#Sa$PcAfE4827`).
Not a random soup and not a guessable `Slug@1234`. Response includes plaintext **once**:

```
{
  tenant: Tenant,
  owner: { username, email, role },
  login: { shop_code, subdomain, domain, url, username, email, password },
  seed: SeedSummary | null   # null unless seed_demo
}
```

List row: tenant fields + `owner_username` + `owner_email` + `days_left` + `subdomain` + `domain` + `url`.

`PATCH /ops/tenants/<id>/` accepts any subset of:
`name`, `slug|subdomain|shop_code`, `status`, `owner_username`, `owner_email` (blank clears), `trial_days`.
Slug rename rewrites staff Django usernames (`{slug}__{login_name}`) and dedicated `shop_<slug>` plan code.
A status change writes AuditLog `tenant.status.update` (`{ before, after }`, actor = the ops user) on the shop; no row when the status stays the same.

## Delete a shop

`DELETE /api/v1/ops/tenants/<id>/` `{ confirm_slug }` → `{ id, slug, deleted: true }`

Permanent. Only for a shop that never issued a GST document. Checked in this order, inside one transaction with the shop row locked:

| Blocked when | 409 code |
|---|---|
| a platform staff account (`is_superuser`) belongs to the shop | `shop_has_platform_staff` |
| any bill was closed (`closed_at` set), any credit note exists, or any document number was used (`DocumentSequence.next_value > 1`) | `shop_has_bills` — keep it and suspend it instead (bills must be kept for GST) |
| status is not `suspended` | `shop_not_suspended` — suspend first, so nobody bills while it is deleted |

`confirm_slug` must equal the shop code (case-insensitive) → else 400 `validation_error`.

Deletes every row of the shop (orders, open/discarded bills, menu, stock, tables, staff, devices, print jobs…), its own `shop_<slug>` plan when no other shop uses it, and `media/catalog/<tenant_id>/` after commit. AuditLog rows stay (their `tenant` becomes null). Writes AuditLog `tenant.delete` (no tenant; `object_id` = old tenant id; payload: slug, name, status, created_at, owner_username, deleted row counts per model).

Every shop row (list + PATCH) carries `delete_blocked: null | "shop_has_platform_staff" | "shop_has_bills" | "shop_not_suspended"` so the UI can explain before anyone types the code. Superadmin shop page → **Shop details** → **Delete shop** panel.

`shop_code` is the login slug. `subdomain` is the host label (`{subdomain}.{domain}`). They match today but are returned as separate fields.

Shop detail UI: editable details, per-line copy, copy-all handoff block, WhatsApp share (link + shop code + username + password).

## Owner trial login

Preferred: `https://{shop_code}.meelmate.in/admin/login` (username + password; no shop code field).  
Apex fallback: `/admin/login?slug=&username=` still works and asks for shop code.

## Bootstrap

`manage.py bootstrap_ops_admin --username meelmate --password '…'`
Internal email defaults to `meelmate@meelmate.in`.

## Unknown subdomain

Cafe host with no matching `Tenant` → enquiry form (not login). See `shop-enquiry.md`.

## Unknown subdomain

Cafe host with no matching `Tenant` → enquiry form (not login). See `shop-enquiry.md`.

## Out of this slice

- Self-serve public signup, Razorpay convert, email invite
- Email notify on new enquiry
