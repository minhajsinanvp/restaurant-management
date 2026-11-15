# Audit log

Append-only record of money, stock, staff and settings actions. Model: `apps.audit.models.AuditLog`.
- No row can be edited or deleted from the app or Django admin, so a void (one audit row) can't be hidden. Only exception: Superadmin **Reset for go-live** on a trial shop deletes that shop's rows except `tenant.reset` rows (`ops-admin.md` § Reset a shop for go-live).
- Fields: `tenant`, `actor`, `action`, `object_type`, `object_id`, `request_id`, `payload`, `created_at`.

## Writing
- `record_audit(...)` (low level) or `audit_request(request, action=..., object_type=..., object_id=..., payload=..., before=..., after=..., approver=..., only_if_changed=False)`.
  - `audit_request` takes tenant, actor and request_id from the request.
  - With `before`/`after` it stores only the changed keys as `payload.changed/before/after`.
- An approved action stores `payload.approved_by = <manager user id>`. When a manager acts without a PIN, that is their own id.

## Actions written
| Action | Where | Payload highlights |
|---|---|---|
| `order.line.void` | orders services | name, quantity, reason, was_status, approved_by |
| `order.cancel` | orders services | number, reason, lines[], approved_by |
| `order.move_table` | orders/table_moves.py (table-moves.md) | number, from_table, to_table (labels), from_table_id, to_table_id |
| `order.merge` | orders/table_moves.py | number, table_label (after), sources[{number, table_label, lines (count moved)}] |
| `order.contact.update` | orders/contact.py `set_order_contact` (takeaway-tokens.md § Parcel contact) | number, has_name, has_phone (bool; the name / phone themselves are never logged); no row when nothing changed |
| `order.parcel` | orders/services.py `set_order_parcel` / table shift (packing-charge.md) | number, before, after (bool), invoice_id (first open bill that followed, "" when none), invoice_ids (only with several open split bills), via (`move_table` when a takeaway was shifted onto a table); no row when nothing changed |
| `order.move_lines` | orders/table_moves.py | from, to (order numbers), to_order_id, from_table, to_table, new_order, lines[{name, quantity, status}] |
| `invoice.pricing` | billing/controls.py | changed, before/after (discount + service charge), approved_by |
| `order.line.discount` | orders/services.py `guard_and_audit_line_discount` (line-discounts.md) | order_id, invoice_id, name, quantity, before{type,value,amount}, after{type,value,amount}, reason, approved_by ("" when free) |
| `invoice.no_charge` | billing/views.py `no_charge` (line-discounts.md) | number, lines[{name, quantity, amount}], gross, reason, approved_by |
| `invoice.payment` | billing/controls.py | method, amount, tip_amount, reference |
| `invoice.close` | billing/controls.py | number, total, tax_amount, discount_amount |
| `invoice.add_items` | orders/quick_sale.py `run_quick_add` (quick-bill.md § Add items to a printed bill; also quick-edit's `add`) | order_id, line_ids[], total_before, total_after |
| `invoice.remove_items` | orders/quick_remove.py `run_quick_remove` (quick-bill.md § Remove items from a printed bill; also quick-edit's `remove`, after its adds: `total_before` = the total with the new rows) | order_id, reason, lines[{invoice_line_id, order_line_id, name, quantity_before, quantity_removed, was_status}], removed_value, total_before, total_after, approved_by |
| `catalog.item.update` / `catalog.variant.update` | catalog views | before/after of price, packing_charge (items, packing-charge.md), name, active, tax profile, category, short_name (variants, receipt.md § Bill looks) |
| `catalog.modifier.group.create` / `.group.update` / `.option.create` / `.option.update` / `catalog.modifier.item_groups` | catalog views (modifiers.md) | create: name, limits / price, reactivated; update + DELETE: before/after of name, min/max, price, active, sort; item_groups: before/after `group_ids` |
| `catalog.kitchen_note.create` / `catalog.kitchen_note.update` | catalog views (kitchen-notes.md) | create: text, category_ids, sort_order, reactivated; update + DELETE: before/after of text, is_active, sort_order, category_ids (comma-joined); no row when nothing changed. Line note edits (`POST /orders/lines/<id>/note/`) are not audited |
| `stock.adjust` / `stock.waste` | inventory views | kind, qty_delta / qty, reason, before/after qty_on_hand |
| `inventory.recipe.save` / `inventory.recipe.delete` | inventory views (inventory.md § Recipe per dish) | object `MenuItem`; save: name, added[{name, qty, unit}], removed[{name, qty, unit}], updated[{name, before, after, unit}], lines (recipe after the save), no row when nothing changed (also the single-link POST); delete: name, lines. Plain rows "Recipe changed" / "Recipe removed" (Menu & stock) |
| `staff.create` / `staff.activate` / `staff.deactivate` / `staff.password_reset` | staff views | login_name, role |
| `tax_profile.create` / `.update` / `.set_default` | tax views | before/after |
| `tenant.settings.update` | tenant settings | waiters_can_bill / packing_charge_enabled / prices_include_tax / tokens / paid_bill_print / manager_pin_required before/after (changed keys only; paid_bill_print by the superadmin since 2026-10-29, `ops/tenants/<id>/bill-printing/`; manager_pin_required by the superadmin since 2026-10-30, `ops/tenants/<id>/manager-pin/`, JSON booleans + `changed`; pos_top_sellers by the superadmin since 2026-10-30, `ops/tenants/<id>/pos-screen/`; ring_food / ring_table / ring_parcel `_on` / `_minutes` by the superadmin since 2026-10-31, `ops/tenants/<id>/waiter-rings/`) |
| `tenant.legal_profile.update` | tenant settings (Agent A) | changed |
| `tenant.status.update` | core/services.py `update_ops_tenant` (superadmin, ops-admin.md) | before, after; no row when unchanged; made active also `trial_ends_at` (cleared) and `paid_until` (paid year started) |
| `tenant.subscription.renew` / `tenant.subscription.update` | core/services.py `_update_paid_year` (superadmin, ops-admin.md § Yearly plan) | before, after (`paid_until` dates); update: no row when unchanged |
| `tenant.delete` | core/shop_delete.py (superadmin, ops-admin.md § Delete a shop) | tenant is null; object_id = old tenant id; slug, name, status, created_at, owner_username, deleted{model: count} |
| `manager_approval.issued` / `manager_pin.set` | auth views | approved_action, requested_by |
| `cashdesk.*` | cashdesk | see day-close.md |
| `biometric.device_add` / `.device_update` / `.device_remove` / `.device_command` / `.settings_update` / `.staff_device_id` / `.staff_consent` / `.staff_hours` | biometric/views.py (biometric.md § Shop API, § Staff consent, § Work hours) | serial_number, label; before/after; kind + queued; device_user_id before/after; consent `given` / `withdrawn`; work_start / work_end before/after |
| `staff.shift_add` / `.shift_edit` / `.shift_remove` / `.shift_restore` / `staff.attendance_request` / `_cancel` / `_approve` / `_reject` | core/attendance_fix.py (staff-shifts.md § Staff app attendance, requests and admin fixes, 2026-10-31) | object = the person (`user`); shift_id or request_id, date / in / out (shop-local), reason; edit: before / after, source; replaced (missed clock-outs hidden by the fix); approve / reject: note |
| `ops.biometric.device_claim` / `.device_release` / `.device_update` / `.device_delete` / `.device_command` / `.profile_create` / `.profile_update` / `.profile_delete` | biometric/ops_views.py (superadmin, biometric.md § Ops) | tenant = the device's shop (claim: new, release: old; none for profiles / deleted pending devices); serial_number; changed + before/after; profile code / settings |

## Viewer
`GET /api/v1/audit/logs/?from=YYYY-MM-DD&to=YYYY-MM-DD&action=&group=&actor=<user id>&page=&page_size=`
- Needs `Cap.REPORTING_READ` (owner/manager). Scoped to the tenant.
- Dates are in the tenant timezone.
- `action` matches exactly, or as a family prefix (`order` matches `order.cancel` and `order.line.void`).
- `group=voids` — only the Voids group (below); an unknown group → 400 `validation_error`. Works with `action` (both must match).
- `page_size` defaults to 50, max 200.
- Row: `{ id, created_at, action, actor{id,name,role}|null, approver{id,name,role}|null, object_type, object_id, request_id, payload }`.
- `meta: { page, page_size, total, actions: [all distinct actions in this shop] }`.

UI: Admin → Reports → **Audit log** (`/admin/audit`). Filters: date, action, staff. The
filters can come in the link: `?from=&to=&action=&group=voids&actor=` (the dashboard **Voids
today** tile opens `?group=voids&from=<today>&to=<today>`; plain tile when Audit log is off). The
Action menu's first choice **Voids (every kind)** is `group=voids`.

### Voids group (2026-10-30)
Every way items come off an order or a bill: `order.line.void`, `order.cancel`,
`order.line.quantity_decrease` (a fired line's quantity cut, with manager approval; payload
order_id, name, before_quantity, after_quantity, voided_quantity, reason, status, approved_by) and
`invoice.remove_items` (whole lines and part removals). Listed once in `apps/audit/groups.py`;
the day report's `voids_count` / `voids_qty` count these rows (reporting.md § Voids). Discarding
an open bill (`invoice.discard`, its lines go back to the order) is not an item void.

## Plain rows (2026-10-30)
Owners and the superadmin read the log as sentences, not ids and JSON (design:
`docs/v2/design/activity-log-designs.html`, picked **C, Needs a look first**). One registry,
`apps/audit/describe.py`, turns every action into a kind, a chip label and a sentence. The
server never prints a currency symbol: money inside text is a token `{m:<amount>}` (e.g.
`{m:1280.00}`) that the client formats with the shop's `currency_code`.

Fields added to every viewer row (shop viewer and superadmin):
- `kind` — `money_lost` · `money_in` · `cash_day` · `menu` · `staff` · `settings` · `sign_in` · `orders` · `other`.
- `label` — chip text: "Item removed", "Bill paid", "Price changed", "Signed in", "KOT sent"…
- `who` — the person's name ("Shabeer"); a MeelMate staff actor (actor not in this shop) → "MeelMate"; no actor → "".
- `text` — the rest of the sentence. Starts lower-case when `who` is set ("removed 1× Peri peri alfaham mandhi (Quarter) from Table 4's bill"), capitalised when `who` is "". May hold `{m:}` tokens.
- `note` — short second line or "": "Wrong item · OK'd by Siju".
- `money` — `{ delta, before, after }` (decimal strings; `before`/`after` may be null) or null. `delta` is signed: "-240.00" money lost, "1640.00" money in.
- `details` — `[{ label, value }]` for the opened row (value may hold `{m:}` tokens): Bill total `{m:500.00} → {m:260.00}`, Reason, Kitchen ("Not sent to the kitchen yet" / "Already sent to the kitchen"), OK'd by "Siju (manager)", Bill "Table 4 · open bill" / "Bill M-0412 · Table 4", Device, and every before → after change in words.
- `needs_look` — the reason text (§ Needs a look) or "".

Bill number and table come from the Invoice / Order the row points at (`object_id`,
`payload.invoice_id`, `payload.order_id`), fetched in bulk per page. A provisional `OPEN-…`
number shows as "open bill". An action missing from the registry gets kind `other` and its code
in words; a test scans the backend for every `action="…"` literal and fails on a missing one.

### Kinds
| kind | Tab | Actions |
|---|---|---|
| `money_lost` | Money lost | Voids group, `invoice.refund`, `invoice.pricing`, `order.line.discount`, `invoice.no_charge`, `stock.waste` |
| `money_in` | Money in | `invoice.payment`, `invoice.close`, `invoice.add_items`, `invoice.reprint`, `invoice.receipt_original`, `invoice.discard`, `invoice.renumbered`, `credit_note.*` |
| `cash_day` | Cash & day | `cash_drawer.open`, `cashdesk.*` |
| `menu` | Menu & stock | `catalog.*`, `stock.adjust`, `inventory.*` (low-stock list) |
| `staff` | Staff | `staff.*`, `manager_pin.set`, `manager_approval.issued`, `biometric.staff_*`, `auth.logout_all`, `auth.device.revoked` |
| `settings` | Settings | `tenant.*`, `tax_profile.*`, `print.*`, `plan.modules.*`, `biometric.device_*`, `biometric.settings_update`, `ops.*` |
| `sign_in` | Sign-ins | `auth.login`, `auth.logout`, `auth.handoff.redeemed` |
| `orders` | Orders & KOT | `order.create`, `order.kot`, `order.move_table`, `order.merge`, `order.move_lines`, `order.parcel`, `order.contact.update`, `order.drop_empty`, `order.line.recall` |

"All" (no kind) is every kind **except `orders`**, so order and KOT rows never bury voids and
refunds; `kind=orders` lists them. An action missing from the registry takes its family's kind
(`cashdesk.*` → cash_day, `catalog.*` / `inventory.*` → menu, `staff.*` / `biometric.staff_*` →
staff, `tenant.*` / `tax_profile.*` / `print.*` / `plan.modules.*` / `ops.*` /
`biometric.device_*` → settings, `credit_note.*` → money_in), else `other` (`kind=other` lists
those; they count in `all` only).

`who` is the sign-in name with a capital first letter ("shabeer" → "Shabeer"; `User` has no
full name). `money` per action: removals / item and bill discounts / no charge / refunds /
pay-outs negative; payments, pay-ins and added items positive; `invoice.pricing` = new total −
old total; day close = the cash difference (`before` expected, `after` counted) when not 0;
`invoice.close` has no `money` (the payment rows carry it, so a bill is not counted twice).
An `invoice.remove_items` delta is what the bill lost, tax included (`total_after − total_before`), not
`removed_value` (the items' own value), so "−₹105" matches "₹252 → ₹147". A KOT row names the food
("sent 2× Parippu vada to the kitchen for Token 1"); the chip says **Add-on KOT** for later sends.

### Needs a look
| Reason text | Rule |
|---|---|
| Drawer opened, no sale | every `cash_drawer.open` (the manual Open drawer button) |
| Refund | every `invoice.refund` |
| Removed after KOT | `order.line.void` or an `invoice.remove_items` line whose `was_status` is not `pending`; every `order.line.quantity_decrease`; `order.cancel` with `approved_by` |
| Price changed in service | `catalog.item.update` (`base_price`) / `catalog.variant.update` (`price`) with the price in `changed`, and the same shop closed a bill (`Invoice.closed_at`) within 2 hours before or after |
| New device | `auth.login` with `payload.new_device` |

### New actions (2026-10-30)
| Action | Where | Payload |
|---|---|---|
| `auth.login` | `auth_views.login` (password sign-in; `apps.audit.services.audit_login`) | `device` (the token's device label), `new_device` (bool: the person has an earlier `auth.login` row, none with this device label — so the first logged sign-in is never "new") |
| `auth.logout` | `auth_views.logout` | `device` (the revoked token's label, "" without one) |
| `order.create` | `orders.services.create_order(audit=True, actor, request_id)` from `POST /orders/` and the quick sale; not a `client_uuid` replay, not a table-move split (no `audit`) | `number`, `table` (label, "" for takeaway / counter), `parcel`, `quick_bill` |
| `order.kot` | `orders.services.send_to_kitchen(audit=True, …)` from send-kitchen, quick sale, quick add (also quick edit), checkout (open orders) | `order_id`, `number`, `table`, `add_on` (lines were sent before), `lines[{name, quantity}]` |
These carry the actor when the request has one, in the sale's own transaction (a sale that
rolls back leaves no row). A service call without `audit=True` writes nothing. Only rows from
the day this shipped exist.

### Shop viewer additions
`GET /api/v1/audit/logs/` also takes `kind=` (a kind above, or `voids` = `group=voids`; unknown
→ 400 `validation_error`); with no kind/action/group, `orders` rows are left out. `meta.counts`
= `{ all, money_lost, money_in, cash_day, menu, staff, settings, sign_in, orders }` for the same
dates and staff. `meta.currency_code` = the shop's currency (for the `{m:}` tokens). `payload` stays in the API; the page no longer shows it (no Raw button). The
Action menu becomes a **Kind** menu: All, Voids (every kind), then the kinds. Old `?action=` /
`?group=voids` links still work.

## Superadmin Activity (2026-10-30)
`GET /api/v1/ops/activity/?shop=<tenant id>&from=YYYY-MM-DD&to=YYYY-MM-DD&kind=&actor=<user id>&page=&page_size=`
- `IsPlatformSuperuser`, no shop slug. Reads every shop's log, **including shops whose Audit log module is off** (the log is always written).
- Dates in the picked shop's timezone, else Asia/Kolkata; no dates = today.
- `kind` as in the shop viewer; `actor` needs `shop` and must be that shop's user; bad values (bad / unknown shop id, bad date, `from` after `to`, unknown kind, bad page) → 400 `validation_error` with `details.<field>`.
- Row = `id`, `created_at` + plain row + `shop { id, name, slug, currency_code, audit_visible, timezone }` + `actor`, `approver` + `technical { action, object_type, object_id, request_id, payload }`.
  - `audit_visible` = the shop's Audit log module is on; `timezone` = the shop's IANA zone ("Asia/Kolkata"), so each row shows in its shop's time.
  - Platform rows (`ops.*` with no shop: device profiles, unclaimed devices) → `shop: null`, `who` "MeelMate".
  - Other rows with no shop belong to a deleted shop (tenant SET_NULL) → `shop { id: null, name: "Deleted shop", slug: "" }`, other fields null.
  - `tenant.delete` rows (the shop is gone) → `name` / `slug` from the payload, `id` = the old shop id (may be null on other deleted-shop rows), `currency_code`, `audit_visible`, `timezone` null.
- `meta`: `page`, `page_size` (50, max 200), `total`, `pagination`, `counts` (as above, ignoring `kind`), `needs_look { count, rows }` (newest 8, same shop/date/actor filters), `shops [{ id, name, slug, audit_visible }]` (every shop, for the filter), `staff [{ id, name, role }]` (only with `shop`).

UI: Superadmin → Shops → **Activity** (`/superadmin/activity`, link filters `?shop=&from=&to=&kind=&actor=`).
Top: "Needs a look today · N" cards. Then tabs with counts (All · Money lost · Money in · Cash
& day · Menu & stock · Staff · Settings · Sign-ins · Orders & KOT). A row: time, shop tag, kind
chip, **who** + text, note, "● needs a look", money on the right; click opens the details and a
closed **Technical details** (action, ids, payload). A shop with its Audit log off shows a
"log off" tag. Superadmin → Shops → a shop links to its Activity.
