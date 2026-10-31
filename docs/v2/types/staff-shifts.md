# Staff shifts — MeelMate ERP V2

Software clock-in / clock-out. Biometric punches attach later to same shift rows.

Plan module: `staff.shifts` (needs `core.staff`; plan-modules.md).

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

## Attendance day view (report v2) — added 2026-10-27

Asked 2026-10-27 (owner saw the first punches from the X2008 at bigdaycafe): a proper daily
attendance table like csap-erp's as the main Attendance view; salary comes later on top of the
same numbers, so this shape is the one payroll reuses.

Same endpoint, same permissions, same 31-day limit: `GET /api/v1/shifts/report/`. New:
`?date=YYYY-MM-DD` = shortcut for `from=to=date` (the day view); when `date` is sent, `from` / `to`
are ignored.

### Work-hours rules (used for late / early / half day)

Stored in the biometric app (biometric.md § Work hours); the report reads them for every shop and
simply leaves late / early / half day empty when none are set — or while the shop's `hr.biometric`
module is off (the owner can't see or edit them then; stored values come back when it is on).

| Rule | Where | Default |
|---|---|---|
| Shift start / end (`work_start`, `work_end`, shop-local `HH:MM`) | shop default + optional per-staff override (both or neither) | none → no late / early marks |
| Late grace (`late_grace_minutes`, 0–120) | shop | 0 |
| Half day below (`half_day_minutes`, 60–720) | shop | none → no half days |

`work_end` ≤ `work_start` means the shift ends the next day (e.g. 16:00–01:00).

### Per-day rules

For each staff row, **every date** of the range gets an `AttendanceDay` (v1 only listed dates
with shifts). Shifts belong to the shop date of their clock-in (unchanged). Staff rows as v1,
except an **owner** is listed only when they have a shift in the range or a device ID (owners
rarely clock in; they shouldn't show as absent every day).

- `worked_seconds` (shown as **Working**) = sum of closed shifts with a real clock-out (unchanged).
- `break_seconds` (**Break**) = gaps between consecutive shifts that day: next clock-in − previous
  real clock-out, only when the previous shift has a real clock-out and the gap is ≥ 0.
- `total_seconds` (**Total**) = last real clock-out − first clock-in; `null` while a shift is open
  or when no shift that day has a real clock-out.
- `punches` = every in / out of the day in time order. An auto-closed shift ("Auto-closed: no
  clock-out punch") gives only its `in` punch and sets `missed_out`.
- Late / early (only when the person has shift times): `late_minutes` = whole minutes from
  expected start to first clock-in when that is more than `late_grace_minutes`, else 0;
  `early_minutes` = whole minutes from last real clock-out to expected end when more than the
  grace, else 0 (`null` when the day has no real clock-out or a shift is still open). Both `null`
  without shift times or without punches. Whole minutes are rounded down (09:10:59 with grace 10
  → 0; 09:11 → 11); the same grace applies to early. Expected start / end are that date's shop-local
  `work_start` / `work_end`, the end on the next day when `work_end` ≤ `work_start`.
- `status` (one value, in this order):
  1. `still_in` — a shift of that day is still open
  2. `half_day` — half-day rule set, no missed clock-out, `worked_seconds` < `half_day_minutes`
  3. `present` — any other day with a shift (a missed clock-out stays `present` + `missed_out`)
  4. `absent` — no shift, date before the shop's today
  5. `not_in` — no shift, date = the shop's today ("Not in yet")
  6. `upcoming` — no shift, date after the shop's today
  7. `not_joined` — no shift, date before the person joined; never counted as absent

  That is the display order. For a day **without** a shift `not_joined` is checked first (else a
  date before joining would be `absent`). "Joined" = the shop date of `date_joined`, or of the
  person's first shift if that is earlier (punches replayed when a device ID is linked can predate
  the account).

```
AttendanceReport += {
  today: "YYYY-MM-DD",                      # shop today
  rules: { work_start: "HH:MM"|null, work_end: "HH:MM"|null,
           late_grace_minutes: int, half_day_minutes: int|null },
  totals += { half_days, absent_days, late_days, early_days, missed_punches, break_seconds }
}

AttendanceReportRow += {
  work_start: "HH:MM"|null, work_end: "HH:MM"|null,   # effective for this person (override or shop)
  half_days, absent_days, late_days, early_days, break_seconds,
  days: { [date]: AttendanceDay }                      # now every date from..to
}
# absent_days counts only `absent` (not not_in / upcoming / not_joined)
# days_present = dates with status present / half_day / still_in (same number as v1)

AttendanceDay {
  date: "YYYY-MM-DD",
  status: "present" | "half_day" | "still_in" | "absent" | "not_in" | "upcoming" | "not_joined",
  first_in: "HH:MM"|null, last_out: "HH:MM"|null,
  worked_seconds: int, break_seconds: int, total_seconds: int|null,
  shifts: int, open: bool, missed_out: bool,
  sources: ("manual" | "biometric")[],
  punches: [{ time: "HH:MM", kind: "in" | "out", source: "manual" | "biometric",
              next_day: bool }],               # next_day: an out after midnight of that date
  late_minutes: int|null, early_minutes: int|null
}
```

### CSV (replaces v1 columns)

- `daily` — one row per staff per date except `upcoming` / `not_joined`:
  `Date, Staff, Role, Device ID, Status, Shift, First in, Last out, Working hours, Break hours,
  Total hours, Late by (min), Early by (min), Punches, Notes`. Status words: Present, Half day,
  Still in, Absent, Not in yet. Shift = `09:00-18:00` or empty. Punches =
  `09:02 in (Fingerprint); 13:30 out (Fingerprint)`, an out after midnight
  `01:10 out (Fingerprint, next day)`, POS punches `(POS)`. Notes as v1 (`Still clocked in`,
  `Missed clock-out`, `Fingerprint`, `POS`). Empty cells: First in / Last out / Total hours /
  Late by / Early by when the value is `null`; a computed 0 is written as `0`. Working / Break hours
  are `0.00` on an absent day.
- `summary` — `Staff, Role, Device ID, Shift, Days present, Half days, Absent, Late days,
  Early days, Working hours, Break hours, Open shifts, Missed clock-outs`, then `Total`.

## Staff app attendance, requests and admin fixes — added 2026-10-31

Asked 2026-10-31: waiters kept tapping the phone app's Floor "Clock in / On shift" pill by
accident, and some shops want staff to see their own attendance (fingerprint or POS) while others
don't. Staff can't change attendance themselves; they **ask**, and the owner / manager approves in
Admin. The owner / manager can also add, change and remove a person's shifts directly.

"Attendance on" below = the shop has `staff.shifts` **or** `hr.biometric`.

### Shop switch (superadmin)

`Tenant.staff_app_attendance` (bool, **default off**, core.0038): "Show attendance in staff app".
Superadmin → shop → **POS screen** tab (`GET|PATCH /ops/tenants/<id>/pos-screen/` gains the field,
same rules and `tenant.settings.update` audit as `pos_top_sellers`). The shop can't see or change
it. Off → the app shows no attendance and staff can't send requests (admin fixes still work).

### StaffShift additions

```
ShiftSource += "admin"     # added by the owner / manager (POST /shifts/)
             | "request"   # a staff request the owner / manager approved
StaffShift += {
  edited_at: datetime | null, edited_by: UUID | null,      # times changed in Admin
  removed_at: datetime | null, removed_by: UUID | null,    # hidden, never deleted
  remove_reason: string
}
```

- A **removed** shift is hidden everywhere — `/shifts/`, `/shifts/me/`, the report and CSV, the
  dashboard, module checks and the fingerprint toggle (the model's default manager leaves it out;
  `StaffShift.all_objects` has every row) — but stays in the database with who / when / why, and
  can be put back. A shop reset wipes it with the rest.
- The machine's own punch log (`AttendanceEvent`) is never changed by any of this.

### Times in a fix

Add / request / change all send shop-local times on a shop date:
`{ date: "YYYY-MM-DD", in_time: "HH:MM", out_time: "HH:MM" | null }`. `out_time` earlier than
`in_time` = the next day (22:00 → 02:00); equal → 400. Rules (400 `validation_error` unless said):

- Not in the future (in or out later than now + 1 min).
- No overlap with the person's other shifts (409 `shift_overlap`, message names the clash). A
  **zero-length** shift (the "Missed clock-out" auto-close, or in = out) never counts as a clash:
  one that starts inside the new times is removed with reason "Replaced by fixed attendance", so
  fixing a missed clock-out is one step.
- `out_time: null` (still in) only for admin add / change, only on the shop's today, and only
  when the person has no other open shift.
- Fixing a "Missed clock-out" shift's out time drops the auto-close note, so it counts as real.

### Staff (the app)

Any signed-in staff member, about **themselves** only. Needs the switch on and attendance on:
`GET` then answers `{ "enabled": false }`, writes 403 `feature_off`.

- `GET /api/v1/shifts/my-days/` → `MyAttendance`
- `POST /api/v1/shifts/requests/` → 201 `AttendanceRequestRow`
  - add: `{ kind: "add", date, in_time, out_time, reason }` (out required)
  - remove: `{ kind: "remove", shift_id, reason }` (own shift, open or closed)
  - `date` (or the shift's clock-in date) within `request_from` .. today (today + the 7 days
    before); `reason` 3–255 characters. 400 when the same shift already has a waiting remove,
    or an add overlaps another waiting add of theirs.
- `POST /api/v1/shifts/requests/<id>/cancel/` → own **waiting** request → `cancelled` (else 409
  `request_closed`).

```
MyAttendance {
  enabled: true,
  timezone, today: "YYYY-MM-DD", request_from: "YYYY-MM-DD",
  days: AttendanceDay[],               # today first, then the 7 days before (8 entries)
  requests: AttendanceRequestRow[]     # mine, newest 20
}
```

### Owner / manager (Admin)

`Cap.STAFF_MANAGE` (owner / manager), attendance on (route gate as `/shifts/report/`).

- `GET /api/v1/shifts/requests/?status=waiting|approved|rejected|cancelled|all` (default
  `waiting`) → `AttendanceRequestRow[]`, newest first, `meta.waiting` = waiting count. A
  non-manager gets only their own (`?status=` still applies).
- `POST /api/v1/shifts/requests/<id>/approve/` `{ note? }` — add → a new shift `source=request`
  (note `Request: <reason>`); remove → the shift is removed with the request's reason. Times are
  checked again (409 `shift_overlap` when something changed since; reject it instead). Not
  waiting → 409 `request_closed`.
- `POST /api/v1/shifts/requests/<id>/reject/` `{ note? }`.
- `POST /api/v1/shifts/` `{ user, date, in_time, out_time?, reason, branch? }` → 201 shift,
  `source=admin`, note = reason. Inactive staff allowed (back pay for someone who left).
- `PATCH /api/v1/shifts/<id>/` `{ date, in_time, out_time, reason }` → new times, `edited_at` set,
  source kept.
- `POST /api/v1/shifts/<id>/remove/` `{ reason }` → hidden (404 when already removed).
- `POST /api/v1/shifts/<id>/restore/` → back (overlap checked; 404 when not removed).
- `GET /api/v1/shifts/?mine=0&removed=1&from=&to=` → removed shifts (manager only).

`reason` 3–255 characters on add / change / remove. Every write is audited (kind Staff):
`staff.shift_add` · `staff.shift_edit` · `staff.shift_remove` · `staff.shift_restore` ·
`staff.attendance_request` · `staff.attendance_request_cancel` ·
`staff.attendance_request_approve` · `staff.attendance_request_reject`; object = the person.

```
AttendanceRequestRow {
  id, user_id, username, role,
  kind: "add" | "remove",
  status: "waiting" | "approved" | "rejected" | "cancelled",
  date: "YYYY-MM-DD", in_time: "HH:MM", out_time: "HH:MM" | null, out_next_day: bool,
  shift_id: UUID | null,         # remove: the shift; add: the shift made on approval
  reason, created_at,
  decided_by_name: string | null, decided_at: datetime | null, decision_note: string
}

StaffShift (list / detail) += { edited_at, removed_at, remove_reason, removed_by_username }
```

### Report additions

- `AttendanceDay.entries` = the day's shifts for Edit / Remove buttons and the app's "remove"
  pick: `[{ id, in: "HH:MM", out: "HH:MM" | null, out_next_day, source, open, missed_out,
  edited }]` in clock-in order (`out` null when open or auto-closed).
- `sources` and `punches[].source` may be `admin` / `request`. CSV punches say `(Admin)` /
  `(Request)`; Notes add `Added by admin`, `Request`, `Edited`.

## Clients

- **Phone app:** Account → Attendance card (when the switch is on): today (status, check in, last
  check out, worked, break, punches), the 7 days before, Request attendance (add missed / remove
  wrong) and My requests. No clock in / out in the app any more (2026-10-31).
- **Web POS:** Clock in · Clock out + on-duty badge
- **Admin → Attendance** (`/admin/attendance`, feature `hr.biometric`, 2026-10-27): opens on the
  attendance table — tabs **Day** (default; date with ‹ › and Today, staff filter, daily CSV for that
  date; each row expands to every punch) · **Summary** (date range, default 1st of month → today;
  per-staff Present / Half day / Absent / Late / Early / Working / Break / Missed outs + total;
  click a name → day grid; daily + summary CSV) · **Devices & setup** (setup card, devices, staff
  device IDs with consent and shift times, punches, rules incl. work hours).
- **Admin → Staff shifts:** "Today" (who is on duty) + "Attendance report" with the same Day /
  Summary components, for shops that clock in on the POS without a device.
- **Admin fixes (2026-10-31), both pages:** a **Requests** tab (count of waiting ones; Waiting /
  Approved / Turned down / All; Approve or Turn down with an optional note). Day view: **Add
  attendance** (anyone, any past date), every row opens (an absent day too) to its shifts with
  **Edit** (date, in, out or "Still in" today, reason) / **Remove** (reason) and **+ Add shift**;
  **Removed on this day (N)** under the table with **Put back**. Superadmin → shop → POS screen:
  "Attendance in the staff phone app" Show / Hide.

## Out of this slice

- Break punches (breaks are the gaps between shifts, § Attendance day view), per-day rosters
  (one shift time per person, not per date), salary calculation, force-close by manager PIN
- Approving requests in the phone app, requests older than 7 days, notifying the manager of a new
  request (Admin shows the waiting count)
