# Audit log

Append-only record of money, stock, staff and settings actions. Model: `apps.audit.models.AuditLog`.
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
| `staff.create` / `staff.activate` / `staff.deactivate` / `staff.password_reset` | staff views | login_name, role |
| `tax_profile.create` / `.update` / `.set_default` | tax views | before/after |
| `tenant.settings.update` | tenant settings | waiters_can_bill / packing_charge_enabled / prices_include_tax / tokens / paid_bill_print / manager_pin_required before/after (changed keys only; paid_bill_print by the superadmin since 2026-10-29, `ops/tenants/<id>/bill-printing/`; manager_pin_required by the superadmin since 2026-10-30, `ops/tenants/<id>/manager-pin/`, JSON booleans + `changed`) |
| `tenant.legal_profile.update` | tenant settings (Agent A) | changed |
| `tenant.status.update` | core/services.py `update_ops_tenant` (superadmin, ops-admin.md) | before, after; no row when unchanged |
| `tenant.delete` | core/shop_delete.py (superadmin, ops-admin.md § Delete a shop) | tenant is null; object_id = old tenant id; slug, name, status, created_at, owner_username, deleted{model: count} |
| `manager_approval.issued` / `manager_pin.set` | auth views | approved_action, requested_by |
| `cashdesk.*` | cashdesk | see day-close.md |
| `biometric.device_add` / `.device_update` / `.device_remove` / `.device_command` / `.settings_update` / `.staff_device_id` / `.staff_consent` / `.staff_hours` | biometric/views.py (biometric.md § Shop API, § Staff consent, § Work hours) | serial_number, label; before/after; kind + queued; device_user_id before/after; consent `given` / `withdrawn`; work_start / work_end before/after |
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
