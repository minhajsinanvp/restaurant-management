# Tables types — MeelMate ERP V2

Floor / dine-in seating. Depends on Core. Orders link via `table` FK (keeps `table_label` as display snapshot).

Feature key: `tables.floor`

## Table

```
TableStatus = "free" | "occupied" | "reserved" | "blocked"

Table {
  id: UUID
  tenant_id: UUID
  code: string              # "T5", unique per tenant
  name: string              # display "Window 5"
  capacity: int
  status: TableStatus
  sort_order: int
  is_active: bool
}
```

## Reservation (light)

```
ReservationStatus = "booked" | "seated" | "cancelled" | "no_show"

Reservation {
  id: UUID
  tenant_id: UUID
  table_id: UUID | null     # null = unassigned
  guest_name: string
  party_size: int
  starts_at: datetime
  notes: string
  status: ReservationStatus
}
```

## Link to Orders

```
Order.table_id: UUID | null
Order.table_label: string   # still filled from table.code for KDS/receipts
```

On create order with `table_id` → `occupy_table` → `occupied` (refuses if **booked** hold still in grace).  
When last active order on that table is billed/cancelled → `free`, or back to `reserved` if another booked hold remains.

Active order = status in `open | in_kitchen | ready | served`.

Party size vs `capacity`: soft warn only — see `reservations.md` hold window (15 before / 15 after).

## API

- `GET/POST /api/v1/tables/`
- `PATCH /api/v1/tables/<id>/` — code / name / capacity / sort_order / is_active
- `DELETE /api/v1/tables/<id>/` — soft-deactivate (refuses if open ticket)
- `GET /api/v1/tables/floor/` — tables + current open order id/number if any (+ `joined_with`, `is_linked` — table-moves.md)
- `POST /api/v1/tables/<id>/status/` — `{ status }`
- `GET/POST /api/v1/tables/reservations/`
- `POST /api/v1/tables/reservations/<id>/status/` — seated | cancelled | no_show

See `docs/v2/types/reservations.md` for UI + rules.

## Admin UI

- `/tables` — create, edit, block/unblock, soft-remove
- `/reservations` — book + manage status

## Out of this slice

- Visual floor editor, split/unjoin tables, waitlist UI (shift + merge: `table-moves.md`)


## Slice 1 fixes (2026-11-07)
- Renaming a table to a code a **removed** table still has → 400 "A removed table still uses that code. Pick another code." (was a 500).
- Table `name` ≤ 128 characters (400, was a 500).
- The "reserved … hold until HH:MM" message shows **shop time** (was the server's zone).
