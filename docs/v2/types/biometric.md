# Biometric — MeelMate ERP V2 (deferred hardware)

Device attendance later. **Do not block software modules.**

Feature key: `hr.biometric`

## User hook (landed)

```
User.biometric_ref: string   # blank until enroll; vendor/device external id
```

Staff set-password / roles / shifts stay password-based. Biometric only **links** identity.

## Future AttendanceEvent (not built yet)

```
AttendanceEvent {
  id: UUID
  tenant_id: UUID
  user_id: UUID | null       # resolved via biometric_ref
  biometric_ref: string      # raw device id if user unknown
  event_at: datetime
  kind: "in" | "out" | "break_start" | "break_end"
  device_label: string
  raw: object                # vendor payload
}
```

## Rules

- Never store fingerprint templates in MeelMate (vendor device only)
- Software **shifts** ship first (`staff-shifts.md`); biometric punches attach later via `biometric_ref`
- Gate device ingest with `HasPlanFeature("hr.biometric")`

## Out of this slice

- Device adapters, payroll, face/fingerprint SDKs
