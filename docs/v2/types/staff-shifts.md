# Staff shifts — MeelMate ERP V2

Software clock-in / clock-out. Biometric punches attach later to same shift rows.

Feature key: `core.staff`

## Concept

Staff starts a **shift** when they begin work; ends it when they leave. One **open** shift per user at a time. Managers see who is on floor.

## StaffShift

```
ShiftSource = "manual" | "biometric"

StaffShift {
  id: UUID
  tenant_id: UUID
  user_id: UUID
  clocked_in_at: datetime
  clocked_out_at: datetime | null   # null = open / on duty
  source: ShiftSource               # default manual
  note: string
  created_at / updated_at
}
```

## Rules

- Clock-in refuses if user already has open shift
- Clock-out closes the open shift for that user (or explicit `shift_id`)
- Inactive users cannot clock in
- Duration = `clocked_out_at − clocked_in_at` when closed (computed in API)
- Biometric (2026-10-24): device punches open / close shifts with `source=biometric` (toggle rule, `biometric.md`)

## API

- `GET  /api/v1/shifts/me/` — current open shift or `null`
- `POST /api/v1/shifts/clock-in/` — `{ note? }` → open shift
- `POST /api/v1/shifts/clock-out/` — `{ note? }` → close open shift
- `GET  /api/v1/shifts/` — list (own by default)
  - `?mine=1` — only self (default for non-manager)
  - `?open=1` — only open shifts
  - `?from=&to=` — filter by clocked_in_at date (tenant TZ, max 31 days)
  - Owner/manager may list all staff; others only self

## Attendance report — added 2026-10-27

Who worked which days and how many hours, for payroll. Built from `StaffShift` rows of **both**
sources (POS clock in/out and fingerprint), so it works with or without a device.

`GET /api/v1/shifts/report/?from=YYYY-MM-DD&to=YYYY-MM-DD[&user=<uuid>][&branch=<uuid>][&export=daily|summary]`

- Owner / manager only (same check as `?mine=0` on the list) → else 403 `forbidden`.
- `from` and `to` required, shop dates, `to ≥ from`, max **31 days** (`from`..`to` inclusive, so
  1–31 Oct is fine, 1 Oct–1 Nov is not) → else 400 `validation_error`. Also 400: `user` / `branch`
  malformed or not of this shop, `export` other than `daily` / `summary`.
- A shift belongs to the shop date of its `clocked_in_at` (a night shift 22:00–02:00 counts on the
  first day). `branch` filters by the shift's branch.
- Staff rows: every **active** staff member of the shop (so absent people show 0 days) plus any
  inactive one with a shift in the range (after the `branch` filter). Sorted by username. `user` =
  just that one (even when inactive with no shift).
- `worked_seconds` adds closed shifts only. An open shift (no clock-out yet) counts the day as
  present, adds 0 and sets `open: true`. A shift whose note is the biometric auto-close note
  ("Auto-closed: no clock-out punch", `apps.core.shift_services.AUTO_CLOSE_NOTE`) adds 0 and sets
  `missed_out: true` (it was closed at its own start time). `days_present` counts every date with a
  shift (open and missed ones too); `open_shifts` / `missed_punches` count those shifts.
- Times are shop-local `HH:MM`.

```
AttendanceReport {
  from, to, timezone: string,
  days: string[],                          # every date from..to
  staff: AttendanceReportRow[],
  totals: { staff_count, days_present, worked_seconds }
}

AttendanceReportRow {
  user_id, username, role, is_active, device_user_id: string,
  days_present: int, worked_seconds: int, open_shifts: int, missed_punches: int,
  days: { [date]: AttendanceDay }          # only dates with at least one shift
}

AttendanceDay {
  first_in: "HH:MM", last_out: "HH:MM" | null,   # null when a shift is still open, or when the
                                                 # day's only clock-outs were auto-closed
  worked_seconds: int, shifts: int, open: bool, missed_out: bool,
  sources: ("manual" | "biometric")[]
}
```

`export=` returns `text/csv; charset=utf-8` (UTF-8 BOM so Excel opens Malayalam names), header
`Content-Disposition: attachment; filename="attendance-<from>-to-<to>[-summary].csv"`. Hours are
decimal with 2 places (`7.50`). Cells starting with `= + - @` (or tab / CR) get a leading `'` (CSV
injection). Role is the label (`Waiter`). The `Accept` header doesn't matter (a download link may
send `text/csv`); errors stay JSON envelopes.

- `daily` — one row per staff per date that has a shift (staff order, then date):
  `Date, Staff, Role, Device ID, First in, Last out, Hours, Shifts, Notes` (Notes: `Still clocked
  in`, `Missed clock-out`, `Fingerprint`, `POS` joined by `; `).
- `summary` — one row per staff: `Staff, Role, Device ID, Days present, Hours, Open shifts,
  Missed clock-outs`, then a `Total` row.

## Clients

- **POS:** Account / floor — Clock in · Clock out + on-duty badge
- **Admin:** Staff shifts page — who is on duty today + recent closed; **Attendance report** tab
  (date range, staff table, day grid, Download daily / summary CSV), linked from Attendance devices

## Out of this slice

- Breaks, scheduled roster, late marks, salary calculation, force-close by manager PIN
