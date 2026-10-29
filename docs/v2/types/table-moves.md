# Table moves: shift, merge, move lines — MeelMate ERP V2

Guests change tables, parties join, a waiter keys items on the wrong table. Today staff void and
re-enter, which fires duplicate KOTs and fills the audit log with fake voids. Phase 3 #1 ("Run the
floor"), slice 2.

Plan module: `tables.floor` (Move / merge, Bill seat; plan-modules.md), on top of `billing.pos`. Capability `Cap.ORDERS_WRITE` (floor roles: owner,
manager, cashier, waiter). No manager PIN: no money changes. Every action is audited.

## Model changes

```
OrderStatus += "merged"         # lines moved into another order; closed like billed/cancelled

Order {
  ...
  merged_into_id: UUID | null   # set with status "merged"
  linked_tables: Array<{ id, code }>   # tables joined into this order by a merge (stay occupied)
  merged_into_number: string | null    # API convenience
}
# API: the order JSON carries both `merged_into` (FK convention, like `table` / `invoice`)
# and `merged_into_id` (same value).

OrderTable {                    # TenantAwareModel: a table joined into an order (merge)
  order_id, table_id            # unique (order, table)
}
```

- `Order.CLOSED_STATUSES = (billed, cancelled, merged)`. Every "is this order closed?" check uses it
  (today several places test `in (BILLED, CANCELLED)`); `ACTIVE_ORDER_STATUSES` excludes merged.
- `table_label` is recomputed on every move: primary table code, then linked codes, joined with `+`
  ("T4+T3"; cut at a `+` with `+..` past 64 chars). Takeaway orders keep their label until moved
  to a table.
- A table is busy when it is the primary table **or** a linked table of an active order.
  `current_order_for_table`, the floor snapshot, `release_table_if_idle` and table deactivate all
  follow links. When an order closes (billed, cancelled, merged), its primary and linked tables are
  released if idle (reservation-hold rules unchanged).
- Merged orders keep their void lines (history) and nothing else.

## Common rules (all three endpoints)

- Orders must be active (`open | in_kitchen | ready | served`), same tenant, same branch.
- Lines on **any** invoice can't move. A source order with lines on a closed invoice can't be
  shifted or merged: "Part of ORD-0042 is already paid — moves are blocked after a bill closes."
  Lines on an open bill: "Discard ORD-0042's open bill first." A *target* order may have an open
  draft bill (moved lines arrive unbilled).
  (Reason: receipts read `table_label` / `number` from the order live; a closed invoice must never
  reprint differently.) For the same reason a merge *target* with a closed bill is refused with
  the "already paid" message when the merge would change its label (a takeaway source does not).
  A shifted order may keep an open draft bill (it is not fiscal yet).
- Target tables: active, same branch, not blocked; a booked reservation hold refuses with the same
  message as opening that table.
- Row locks: orders in id order, then tables (`select_for_update`); checks run inside the lock.
- `Idempotency-Key` honoured like other POS mutations. The POS never queues these offline.
- Errors: 400 `validation_error` with a staff-readable `message`. An unknown (or other shop's)
  `<id>` → 404 `not_found`; unknown / other-shop ids in the body (`table_id`, `order_ids`,
  `line_ids`, `to_order_id`, `to_table_id`) → 400 `validation_error` ("Table not found.").

## Endpoints

### Shift — `POST /api/v1/orders/<id>/move-table/` `{ table_id }`
- Target must have no active order (primary or linked) → else "T5 has ORD-0042 open — use Merge."
  Not the order's own primary or linked table.
- Takeaway order → table is allowed (guests sat down). Table → takeaway is not in this slice.
- Effects: occupy target, `order.table = target`, recompute label, release old primary if idle.
  Linked tables stay.
- Kitchen: fired lines still to deliver (`preparing`, `ready`) → one `kot_move` job per station
  (see Printing), "T3 → T5". No KOT re-fire.
- Audit `order.move_table` `{ number, from_table, to_table }`. Returns the `Order`.
- Parcel (packing-charge.md): a takeaway shifted onto a table gets `is_parcel = false`; an open
  bill drops its packing charge and is re-priced (refused when the new total < paid), audited
  `order.parcel` `{ …, via: "move_table" }`. Open bills are locked before the order. A dine-in
  order keeps its flag on table → table shifts. Merge and move lines keep the target's flag (a new
  ticket on a free table is dine-in).

### Merge — `POST /api/v1/orders/<id>/merge/` `{ order_ids: UUID[] }` (1–5)
- `<id>` is the target; `order_ids` are merged into it (distinct, not the target).
- Effects per source: all its lines (incl. void) → target; source `status = merged`,
  `merged_into = target`; the source's primary + linked tables become linked tables of the target
  (they stay occupied — the guests are still sitting there). Takeaway sources just merge.
- Target status is recomputed from its lines (an `open` target that receives fired lines →
  `in_kitchen`; `ready`/`served` that receives pending/preparing lines → `in_kitchen`). Rule
  (`orders.table_moves.recompute_order_status`): `open` stays open while nothing is fired; any
  pending/preparing line → `in_kitchen`; else `ready`, or `served` when every line is.
- A takeaway target joined by seated sources takes the first incoming table as its primary
  table (the rest are linked), so a dine-in order always has `table`.
- Kitchen: no slip (food for T3 still goes to T3, which is now part of the joined order). KDS shows
  the lines on the target ticket; source tickets disappear.
- Audit `order.merge` `{ number, table_label, sources: [{ number, table_label, lines }] }` (`lines` =
  how many lines moved, incl. void). Returns the target `Order`.

### Move lines — `POST /api/v1/orders/<id>/move-lines/` `{ line_ids: UUID[], to_order_id? , to_table_id? }`
- Exactly one of `to_order_id` (an active order) or `to_table_id` (a table with no active order →
  a new order is opened there for the actor, same branch, table occupied). A `to_table_id` that has
  an active order → "T3 has ORD-0042 open — pick that order."
- Lines must belong to `<id>`, not void, not on an invoice. Seat labels and statuses are kept.
- If every non-void line of the source moves, the source becomes `merged` into the target and its
  tables are released if idle (the guests moved; nothing is linked).
- Both orders' statuses are recomputed. If what stays on the source is all on closed bills (its
  unbilled items left), the source is finalised `billed` and its tables released, as if its last
  bill had just closed.
- Kitchen: moved lines in `preparing`/`ready` whose table label changes → `kot_move` per station
  (`order_number` = the source, i.e. the KOT the kitchen holds; `to_order_number` = the target).
- Audit `order.move_lines` `{ from, to, to_order_id, from_table, to_table, new_order, lines: [{ name, quantity, status }] }`.
- Returns `{ from_order: Order, to_order: Order }`.

## Floor

`GET /api/v1/tables/floor/` rows gain:

```
joined_with: string[]     # other table codes on the same order ("T4"), [] when not joined
is_linked: bool           # this table is a linked (not primary) table of current_order
```

`current_order_id/number` on a linked table = the order it is joined into.

## Printing — `kot_move`

New `PrintJob.Kind.KOT_MOVE = "kot_move"`, routed per station like KOTs (only the stations that
hold the moved fired lines), only when `print_kot_on_send` is on.

```
payload {
  order_number, from_table, to_table,     # labels, e.g. "T3" → "T5"
  sent_at, sent_at_local, station_code, station_name,
  lines: Array<{ name, quantity, seat, kitchen_note, modifiers: string[] }>   # kitchen_note ≤ 80 (kitchen-notes.md)
  to_order_number?: string                # move lines only, when the lines landed on another ticket
}
```

- **Delivered only to agents that list `kot_move` in `kinds=`** (agent 0.5.0). Agents before 0.5.0
  render any unknown `kot_type` as a NEW KOT, so a move must never be sent as a `kot` job — the
  kitchen would cook it again.
- Agent 0.5.0 prints: `** TABLE MOVE **`, `T3 -> T5` (large), order number + time, the lines with
  qty, modifiers and kitchen note, footer `Deliver to T5 - do not cook again`. Agent version stays 0.5.0
  (unreleased; ships with modifiers). It also prints `Now on ORD-0043` when `to_order_number` is
  set, a `Moved Qty` total, and honours the station `kot_layout` (header, big items, seat, copies).

## Backend (as built, 2026-10-17)

- `apps/orders/table_moves.py`: `move_order_table`, `merge_orders`, `move_order_lines`,
  `recompute_order_status`, `table_label_for`; `TableMoveError` (a `ValueError`) → 400.
- `apps/tables/services.py`: `active_orders_on_tables`, `current_order_for_table`, `table_is_busy`,
  `order_table_ids`, `release_order_tables_if_idle` follow `OrderTable` links.
- `apps/printjobs/services.py::enqueue_kot_move_jobs` (KOT routing; never a `kot` job).
- Migrations `orders.0009_table_moves`, `printjobs.0007_printjob_kind_kot_move` (choices only).

## POS UI

- Ticket page: **Move / merge** action (active orders, online only; offline shows "Table moves need
  a connection"). Sheet with:
  - **Move table**: free tables (reserved ones listed with a hold hint; the API decides).
  - **Merge into this ticket**: other active orders in the branch (table label, number, total).
  - With lines ticked: **Move N items** → pick a free table or an active order.
  Confirm step names the effect ("Move ORD-0041 from T3 to T5?"). After a move-lines that empties
  the source, navigate to the target ticket.
  - Built in `web/src/components/pos/TableMoveSheet.tsx` + `web/src/lib/pos/tableMoves.ts`. Targets
    come from `GET /tables/floor/` + `GET /orders/?active=1`, fetched when the sheet opens. Order
    totals are summed client-side from non-void lines (Order has no `total`).
  - Merge sends one source per confirm (the API accepts up to 5).
  - The Move items picker is pre-filled with the lines ticked on the ticket. Lines on any bill are
    greyed out. Works while a bill is open on other lines.
  - Direct `api()` call with one `Idempotency-Key` per picked target, reused on retry. Never queued.
  - Not offered while this ticket still has unsynced outbox jobs (own path, scope or line path):
    they would replay against a closed or moved order.
- A ticket opened on a merged order (stale tab) shows "Merged into ORD-0042" with a link
  (`merged_into` or `merged_into_id`, plus `merged_into_number`). Read-only, no polling.
- Floor: joined tables show "Joined · ORD-0042" (both tables open the same ticket).
- KDS: no change (labels update; source tickets disappear on merge). Moved lines keep their id, so
  a ticket whose fired lines were all announced already does not chime as a new KOT.

## Out of this slice

- Unjoin / split a joined table, join a free table without merging an order
- Table → takeaway, moving billed lines (needs invoice table/number snapshot)
- KDS "moved" flash; move slips for agents before 0.5.0
- RN app (`meelmate-app`) support for `merged` status
