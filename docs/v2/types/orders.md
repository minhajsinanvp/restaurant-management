# Orders / KDS types — MeelMate ERP V2

Kitchen + floor order lifecycle. Depends on Catalog. Can create Billing invoice when guest pays.

Plan module (plan-modules.md): taking orders, tickets and KOT are `billing.pos`; the kitchen
screen (`/orders/kds/*`, KDS app) is `orders.kds`.

Links to Tables via optional `table` FK; `table_label` still snapshotted for KDS/receipts.

## Order

```
OrderStatus = "open" | "in_kitchen" | "ready" | "served" | "billed" | "cancelled" | "merged"  # merged: table-moves.md

Order {
  id: UUID
  tenant_id: UUID
  number: string              # ORD-0001 per tenant
  status: OrderStatus
  table_id: UUID | null       # apps.tables.Table
  table_label: string         # snapshot from table.code (or free text)
  table_capacity: int | null  # from table.capacity (API); null takeaway — seat chips A..N
  client_uuid: UUID | null    # offline idempotency
  notes: string
  is_parcel: bool             # packing-charge.md; default true for takeaway
  token_number: int | null    # takeaway-tokens.md; daily per branch
  token_label: string         # "Token 23" or ""
  invoice_id: UUID | null     # set when billed
  taken_by: StaffRef | null   # who took the order (staff-sales.md); null = not recorded
  served_at: datetime | null  # Served / parcel Given, or every sent dish served (waiter-rings.md § 2)
  created_at / updated_at
}
```

## OrderLine

```
OrderLineStatus = "pending" | "preparing" | "ready" | "served" | "void"

OrderLine {
  id: UUID
  tenant_id: UUID
  order_id: UUID
  menu_item_id: UUID
  variant_id: UUID | null
  name_snapshot: string
  quantity: Decimal
  unit_price: Decimal         # snapshot for later bill (incl. modifier prices)
  modifiers: Array<{ option_id, group_id, group_name, name, price }>  # modifiers.md; [] when none
  status: OrderLineStatus
  kitchen_note: string        # "Less spicy, No onion · for kid" — ≤ 80 chars (kitchen-notes.md)
  seat: string                # optional seat/guest label — split bill
  invoice_id: UUID | null     # set when line billed (partial OK)
  void_reason: string         # set when voided — see void-line.md
  discount_type: "none" | "percent" | "fixed" | "nc"   # item adjustment (line-discounts.md)
  discount_value: Decimal     # percent or money; 100 for nc; 0 for none
  discount_reason: string
  discount_amount: Decimal    # money off the line (recomputed on qty change), ≤ qty × unit_price
}
```

## Flow

1. Create **open** order (+ lines) → send kitchen → **in_kitchen**
   - Dine-in: `table_id` set → occupy table; label = table code
   - Takeaway: omit `table_id`; label defaults to `Takeaway` (see `takeaway.md`)
2. Guest orders more → add lines (`pending`) → **send kitchen again** (fire-new: only pending lines)
3. KDS: bump line preparing → ready; order → ready when all active lines ready/served
4. **Cancel** (before bill) → status `cancelled`, release table if idle
5. **Bill:** create Invoice from order lines (full or split by `line_ids` / `seat`) → lines get `invoice_id`; order `billed` only when all active lines billed + free table (primary and linked)
6. Stock deduct on **invoice close** (Billing), not on kitchen send
7. **Move / merge** (table-moves.md): shift to a free table, merge tickets (source → `merged`, `merged_into`, tables joined as `linked_tables`), move lines. `Order.CLOSED_STATUSES = (billed, cancelled, merged)` — adding lines, sending, billing, voiding refuse a closed order

## API

- `GET/POST /api/v1/orders/`
  - Query: `status`, `no_table=1`, `active=1` (exclude billed/cancelled/merged), `taken_by=<uuid>|me|none` (staff-sales.md)
  - `POST` records the signed-in user as `taken_by`; a table move onto a free table copies the source's `taken_by` (staff-sales.md)
- `GET /api/v1/orders/<id>/`
- `POST /api/v1/orders/<id>/lines/` — `{ menu_item_id, variant_id?, quantity?, seat?, kitchen_note?, modifier_option_ids? }` (`quantity` default 1, must be > 0 and ≤ 999, else 400 "Quantity must be more than 0." / "Quantity can be at most 999." (slice 1, TKT 5 / BIL 3); modifiers validated per `modifiers.md`)
- `POST /api/v1/orders/<id>/send-kitchen/` — fire pending lines (open or already in kitchen/ready/served)
- `POST /api/v1/orders/<id>/parcel/` — `{ is_parcel }` (see `packing-charge.md`)
- `POST /api/v1/orders/<id>/served/`, `POST /api/v1/orders/<id>/ring/` `{ snooze_minutes } | { done: true }`, `GET /api/v1/orders/rings/` — waiter rings: Served / parcel Given, snooze / Done, my due rings (see `waiter-rings.md`)
- `POST /api/v1/orders/<id>/cancel/` `{ reason }` (required, ≥3 chars) — cancel + release table. Needs manager approval `cancel_order` when any line was fired to kitchen (manager-approval.md). Audited `order.cancel`.
- `POST /api/v1/orders/<id>/drop-empty/` — leaving a ticket with no items: removed when never used (token given back when still the newest), else cancelled "No items left" (quick-bill.md § Leaving an empty bill). Audited `order.drop_empty` / `order.cancel`.
- `POST /api/v1/orders/lines/<id>/status/` — `{ status }` (not void)
- `POST /api/v1/orders/lines/<id>/void/` — `{ reason }` (see `void-line.md`)
- `POST /api/v1/orders/lines/<id>/seat/` — `{ seat }`
- `POST /api/v1/orders/lines/<id>/note/` — `{ kitchen_note }` on a pending line (see `kitchen-notes.md`)
- `POST /api/v1/orders/lines/<id>/discount/` — item discount / complimentary (see `line-discounts.md`)
- `POST /api/v1/orders/lines/<id>/quantity/` — `{ quantity, reason? }` (unbilled active lines; stock-checked). Lowering qty on a line already fired (status ≠ `pending`) is a partial void: `reason` ≥ 3 chars + `Approval.VOID_LINE` bound to the line (manager-approval.md).
- `GET /api/v1/orders/kds/` — kitchen queue
- `POST /api/v1/orders/<id>/move-table/`, `.../merge/`, `.../move-lines/` — shift / merge / move lines (see `table-moves.md`)
- `POST /api/v1/orders/<id>/bill/` — optional `{ line_ids?, seat?, client_uuid? }` (offline idempotent; see `split-bill.md`, `offline.md`)
- `POST /api/v1/orders/quick-sale/` — counter quick bill: order + lines (+ kitchen, bill, pay, close) in one transaction (see `quick-bill.md`)

## Out of this slice

- KOT print routing, course firing, manager PIN for void


## Money safety rules (slice 1, 2026-11-07)
- **One open ticket per table (Q6):** `POST /orders/` with a `table_id` whose table already has an active order (primary or merged) → 400 `order_error` "T4 already has an open ticket (ORD-0123). Open that ticket." The table row is locked, so two taps at once can't both open one. A `client_uuid` replay still returns the same order.
- `table_label` ≤ 64 characters (400, was a 500).
- Order numbers come from a per-shop counter (running-numbers.md): no break after ORD-9999, no repeat when the newest empty order is dropped.
