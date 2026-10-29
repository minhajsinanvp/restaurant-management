# Reservations UI — MeelMate ERP V2

Book a guest for a future slot; optional table hold. Model already in `apps.tables`.

Plan module: `tables.reservations` (needs `tables.floor`; plan-modules.md).

## Concept

Host books **guest + party size + time** (± table). Assigned table stays **reserved** so walk-ins cannot snatch it on POS until host **Seats** (or cancel / no-show / grace ends).

## Hold window (global cafe default)

Aligned with common practice (OpenTable / NRA-style):

| | Minutes | Meaning |
|---|---------|---------|
| **Early** | 15 before `starts_at` | Guest may arrive / host may Seat |
| **Grace** | 15 after `starts_at` | Table still held if late |
| After grace | — | Walk-in OK; host may mark **no_show** |

Constants: `HOLD_BEFORE_MINUTES = 15`, `HOLD_AFTER_MINUTES = 15` (tenant settings later).

## Party size vs table capacity

**Soft only** — party need **not** equal capacity.  
If `party_size > table.capacity`, UI warns; booking still allowed (combine tables / judgment).

## Status flow

```
booked → seated | cancelled | no_show
```

- **booked** — waiting; table reserved; **POS cannot open ticket** while hold active
- **seated** — guest arrived → table freed for ticket; staff opens POS on that table
- **cancelled** / **no_show** — release table if no other booked hold

## Rules

- Create: `status=booked`; if `table` free → `reserved`
- Walk-in / `occupy_table` / create order: refuse if table has **booked** reservation still inside grace (`now ≤ starts_at + 15m`)
- Past grace: walk-in allowed (table may still show reserved until no_show/cancel — occupy clears)
- Seated: release reserved → free so POS can open
- Cancel / no_show: release if no other booked on that table

## API

- `GET  /api/v1/tables/reservations/` — `?status=` · `?from=` · `?to=`
- `POST /api/v1/tables/reservations/` — create (soft capacity)
- `POST /api/v1/tables/reservations/<id>/status/` — seated|cancelled|no_show
- Serializer extras: `hold_from`, `hold_until`, `capacity_warning` (bool)

## Clients

- **Admin `/reservations`** — book + Seat / Cancel / No-show; warn if party > capacity; show hold window
- **POS floor** — today’s bookings; reserved tile blocked until Seated / grace end

## Out of this slice

- Auto no-show cron, waitlist, deposit, SMS, tenant-configurable minutes
