# Packing charge (parcel orders) — MeelMate ERP V2

₹5 for a biryani box, ₹3 for a curry cup: a per-item packing charge added automatically to parcel
(takeaway) bills, shown as its own row on the bill and taxed like the food. Phase 3 #1 ("Run the
floor"), slice 5.

Feature key: `billing.pos` (always on). Depends on Catalog, Orders, Billing, Shop settings.

## Rules

- **Per item, per unit.** `MenuItem.packing_charge` (₹, ≥ 0, default 0). No flat per-order or
  carry-bag charge (consumer forums have penalised carry-bag charges; per-container charges
  disclosed on the menu are the norm).
- **Only on parcel orders**, only when the shop turns it on. `Order.is_parcel` defaults to `true`
  for takeaway (no table) and `false` for dine-in; staff can toggle it (a dine-in guest packing
  everything, or a takeaway eaten at the counter). Shifting a takeaway order onto a table
  (`table-moves.md`) turns it off — the guests sat down (an open bill follows, audited
  `order.parcel` with `via: "move_table"`). Table → table shifts, merges and move lines keep the
  target order's flag; move lines onto a free table opens a dine-in ticket (`false`).
- **GST:** packing is part of the composite supply of food, so it is taxed at the line's own rate
  and SAC. It is added to each line's taxable value **after** discounts and service charge: bill and
  item discounts never reduce packing, and the service charge is not computed on it.
- **Complimentary:** an NC line has no packing; a whole-bill NC bill has none (the bill keeps
  `packing_applied`, every line is nc → 0; undoing a line with the item endpoint brings its
  packing back).
- Stock: unchanged (no container stock in this slice).

## Fields

```
Tenant / GET|PATCH /tenant/settings/ {
  packing_charge_enabled: bool        # default false; owner/manager (Cap.SHOP_SETTINGS_WRITE)
}

MenuItem {
  packing_charge: Decimal             # per unit, ≥ 0, default "0.00" (catalog write = owner/manager)
}

Order {
  is_parcel: bool                     # default: table is null
}

InvoiceLine {
  packing_unit_charge: Decimal        # snapshot of MenuItem.packing_charge when billed
  packing_amount: Decimal             # qty × unit when the bill applies packing and the line isn't nc
}

Invoice {
  packing_applied: bool               # order.is_parcel AND tenant.packing_charge_enabled, set on create
  packing_charge_amount: Decimal      # Σ line packing_amount
}
```

## Bill math (extends `line-discounts.md` / `discounts.md`)

1. line nets = qty × unit_price − item discount (unchanged)
2. bill discount on Σ nets, service charge on the after-discount base (unchanged)
3. **per line `taxable_value = net − bill-discount share + service share + packing_amount`**
4. GST per line on that taxable value; total and round-off as today

Bills with `packing_applied = false` (every existing bill) compute exactly as before.

## API

- `POST /api/v1/orders/<id>/parcel/` `{ is_parcel: bool }` — active orders, `Cap.ORDERS_WRITE`,
  `@idempotent`, no PIN, audited `order.parcel` `{ number, before, after, invoice_id }`. When the
  order has an **open** bill, the bill's `packing_applied` follows (= `is_parcel` AND the shop
  switch at that moment) and it is recalculated (refused when the new total < amount paid). Split
  bills: every open bill of the order follows (audit adds `invoice_ids`). Closed bills never
  change. Returns the `Order`.
  - **Billing rights with an open bill:** the toggle then changes the amount due, so the caller
    must also be allowed to bill (`billing_permissions.user_can_create_bills`: waiters only while
    `Tenant.waiters_can_bill`) → else 403 `bill_forbidden` (same as bill pricing / item
    discounts). With no open bill, `Cap.ORDERS_WRITE` alone is enough. Checked under the locks.
  - Errors: 404 `not_found` (other shop / unknown order) · 400 `validation_error` (`is_parcel`
    missing / not a boolean, order not active, total below paid — "Remove payments first", a bill
    made / discarded meanwhile — "Refresh and try again") · 403 `role_forbidden` (kitchen) /
    `bill_forbidden`. A request that changes nothing returns 200 with no audit row (also for
    callers without billing rights).
  - Locking: open bills (id order) → order, like close / discard / item discounts.
- `create_invoice_from_order` sets `packing_applied` and snapshots each line's
  `packing_unit_charge` from the menu item.
- Toggling `packing_charge_enabled` affects new bills only (and a later parcel toggle on an open
  bill reads the switch at that moment).
- `packing_charge_enabled` is also returned by `GET /tenant/me/` and the login payload's
  `tenant` (so the POS can hide the Parcel chip without another call); audited
  `tenant.settings.update`.
- Catalog item create/PATCH accept `packing_charge` (2 dp, ≥ 0 → else 400 `validation_error`);
  item payloads return it. Changes are audited in `catalog.item.update` like the price.
- Direct `POST /billing/invoices/<id>/lines/` also snapshots `packing_unit_charge`, but a bill
  made without an order has `packing_applied = false`.
- Migration: `Order.is_parcel` is added with `db_default=false`, then only **active** takeaway
  orders (no table) are backfilled to `true`; closed orders keep `false` (their bills never had
  packing and they can't be billed again). Existing bills get `packing_applied = false`.

## Receipt, print, reports

- Receipt payload: `packing_charge_amount` and lines `packing_amount`; totals row **"Packing
  charge"** after service charge, before taxable value (only when > 0). Agent 0.5.0 (unreleased)
  prints the row; older agents print correct totals without it.
- Day close / X / Z: sales summary gains `packing` (Σ `packing_charge_amount` of closed bills);
  Z payload too. The agent prints the Z row only when > 0.
- Credit notes refund the line's stored taxable value + tax (packing included) as today.

## Admin UI

- `/admin/menu` item drawer: **Packing charge (per unit, parcel orders)** field.
- Shop settings (where `waiters_can_bill` lives): **Charge packing on parcel orders** toggle with a
  hint to show the charges on the menu board.

## POS UI

- Ticket header: **Parcel** toggle chip (on by default for takeaway) → `POST /orders/<id>/parcel/`.
  Queued offline as `order.parcel` (scope = order) only while the order has no open bill; with an
  open bill it is online only (it changes the amount due). Hidden when the shop has packing off.
- Ticket/bill totals show "Packing charge" (ticket preview = Σ qty × item packing_charge when parcel
  and enabled; the bill shows the server amount).
- Menu tile price hint unchanged.

## Out of this slice

- Variant-level packing (Half vs Full box), container stock items
- Flat per-order / delivery charges (comes with phone/delivery orders)
- Takeaway token numbers (separate slice)
