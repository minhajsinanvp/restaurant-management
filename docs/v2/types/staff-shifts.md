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
- Biometric later: create/update shift with `source=biometric` via `AttendanceEvent` → same model

## API

- `GET  /api/v1/shifts/me/` — current open shift or `null`
- `POST /api/v1/shifts/clock-in/` — `{ note? }` → open shift
- `POST /api/v1/shifts/clock-out/` — `{ note? }` → close open shift
- `GET  /api/v1/shifts/` — list (own by default)
  - `?mine=1` — only self (default for non-manager)
  - `?open=1` — only open shifts
  - `?from=&to=` — filter by clocked_in_at date (tenant TZ, max 31 days)
  - Owner/manager may list all staff; others only self

## Clients

- **POS:** Account / floor — Clock in · Clock out + on-duty badge
- **Admin:** Staff shifts page — who is on duty today + recent closed

## Out of this slice

- Breaks, scheduled roster, payroll export, force-close by manager PIN
- Biometric device ingest (`hr.biometric`)
