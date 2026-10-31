# Reservations UI — MeelMate ERP V2

Book a guest for a future slot; optional table hold. Model already in `apps.tables`.

Plan module: `tables.reservations` (needs `tables.floor`; plan-modules.md).

## Concept

Host books **guest + party size + time** (± table). Assigned table turns **reserved** once the hold window opens, so walk-ins cannot snatch it on POS until host **Seats** (or cancel / no-show / grace ends). Before the window (later today, tomorrow, next week) the table stays free for walk-ins.

## Hold window (global cafe default)

Aligned with common practice (OpenTable / NRA-style):

| | Minutes | Meaning |
|---|---------|---------|
| Before window | — | Walk-in OK (a booking for later does not hold the table) |
| **Early** | 60 before `starts_at` | Table held; guest may arrive / host may Seat |
| **Grace** | 15 after `starts_at` | Table still held if late |
| After grace | — | Walk-in OK; host may mark **no_show** |

Constants: `HOLD_BEFORE_MINUTES = 60`, `HOLD_AFTER_MINUTES = 15` (tenant settings later).

Until 2026-10-31 the hold started at **booking time**, so a booking days ahead blocked the table; the app and POS floor only list today's bookings, so such a table looked free but refused every order.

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

- Create: `status=booked`; if `table` free **and** the hold window is already open → `reserved`
- Walk-in / `occupy_table` / create order: refuse if table has a **booked** reservation whose hold window covers now (`starts_at − 60m ≤ now ≤ starts_at + 15m`)
- Past grace: walk-in allowed
- Floor (`GET /tables/floor/`): a table with no order shows `reserved` only while a hold window covers now, else `free` (the saved status may lag; the floor follows the clock). Admin `/tables/` still shows the saved status.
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
