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
- `POST /api/v1/ops/tenants/<id>/clear-demo/` — soft-clear demo pack (menu, categories, tables, stock, supplier, demo staff — signed out; owner kept). Recipe links stay on the hidden items, so Load demo brings them back as they were (since 2026-10-29; before, they were deleted).
- `GET|POST /api/v1/ops/tenants/<id>/clear-data/` · `POST …/clear-data/<clear_id>/restore/` — soft-clear any shop data module by module, and restore it (§ Clear shop data)
- `POST /api/v1/ops/tenants/<id>/owner-password/` `{ password }` — reset owner login
- `GET|PATCH /api/v1/ops/tenants/<id>/manager-pin/` `{ manager_pin_required: bool }` → `{ manager_pin_required, managers_with_pin }` — the shop's one Manager PIN switch (manager-approval.md § Shop setting, since 2026-10-30)
- `POST /api/v1/ops/tenants/<id>/print-agent-token/` `{ action?: "create"|"rotate"|"confirm"|"republish", rotate?: bool }`
  - **create** — mint/show token (default)
  - **confirm** — lock after cafe Mac app built (rotate blocked; copy still ok)
  - **republish** — unlock (modal warn: old app breaks until rebuild)
  - **rotate** — new token (fails if confirmed)
- `GET|PATCH /api/v1/ops/tenants/<id>/bill-look/` → `{ bill_look: "classic"|"khamang", bill_brand_line, bill_upi_qr, bill_waiter_name }` — the shop's bill look and bill switches (receipt.md § Bill looks; `bill_waiter_name` since 2026-10-30: waiter's name on bills, default off). PATCH any subset; switches must be JSON booleans, else 400 `validation_error` naming the field; audited `tenant.settings.update`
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

## Clear shop data (soft)

Superadmin shop page → **Shop details** → **Clear data** panel (above Delete shop). Hides a shop's data module by module, for any shop status. Nothing is deleted: rows get `is_active=false`, exactly as the shop admin's own Remove does, and every clear can be restored once.

```
GET  /api/v1/ops/tenants/<id>/clear-data/
  → { modules: ClearModule[], open_table_tickets: int, history: ShopDataClear[] }   # history: newest 10
POST /api/v1/ops/tenants/<id>/clear-data/  { modules: string[], confirm_slug }
  → 201 { clear: ShopDataClear }
POST /api/v1/ops/tenants/<id>/clear-data/<clear_id>/restore/
  → 200 { clear: ShopDataClear }

ClearModule   { key, label, hint, count, summary }   # count = active rows a clear would hide now;
                                                     # summary e.g. "6 categories · 42 menu items"
ShopDataClear { id, modules: string[], counts: { <module>: int }, created_at, cleared_by: string | null,
                restored_at: string | null, restored_by: string | null,
                restore_counts: { <module>: int }, restore_notes: string[] }
```

Modules run in this order, inside one transaction with the shop row locked:

| key | Hides | Kept / rules |
|---|---|---|
| `menu` | categories, menu items | Sizes and recipe links stay on the hidden items. Item quick codes are released (as Remove does) and saved; restore puts each back when no active item uses it. |
| `addons` | add-on groups | Options stay inside the hidden group. |
| `kitchen_notes` | kitchen note presets | Restore stops at the 40-active limit. |
| `tables` | tables (status → `free`, blocked stays blocked) | 409 `tables_in_use` while any table has an open ticket. |
| `stock` | stock items | The recipe links that use them are taken off and saved in the clear, then put back on restore. A hidden stock item would otherwise still block sales ("Insufficient stock for …") that nobody can top up. |
| `suppliers` | suppliers | — |
| `staff` | staff logins, signed out on every device | Owner and MeelMate staff (`is_superuser`) logins. |
| `branches` | branches | The default branch. |
| `tax_rates` | GST rates | The default rate, and any rate an active menu item still uses (`menu` runs first, so ticking both frees them). |

Never touched: orders, bills, credit notes, cash desk, stock movements, purchase orders / receipts / transfers, reservations, attendance, print jobs, audit log, shop settings.

Restore switches back on exactly the rows that clear hid and that are still off (the owner may have re-added some). Skipped rows are listed in `restore_notes` in plain words: a quick code another item took, kitchen notes over the limit, a recipe link whose item or stock is gone or already linked.

Errors: 400 `validation_error` (no or unknown module, wrong `confirm_slug`, platform shop); 409 `tables_in_use`; 409 `already_restored`; 404 `not_found`.

Audit: `tenant.data.clear` (payload `modules`, `counts`) and `tenant.data.restore` (`modules`, `counts`, `notes`), tenant = the shop, actor = the ops user, object = the `ShopDataClear` row. `ShopDataClear` (core, tenant-owned) keeps the hidden row ids, released codes and recipe links, so it is deleted with the shop.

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
