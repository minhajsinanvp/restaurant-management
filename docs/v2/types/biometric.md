# Biometric attendance — MeelMate ERP V2

Fingerprint / face attendance devices punch staff in and out. Punches open and close the same
`StaffShift` rows the POS clock in/out uses (`staff-shifts.md`, `source = "biometric"`).

Feature key: `hr.biometric` (superadmin → shop modules). App: `backend/apps/biometric/`.

First device family: **eSSL / ZKTeco "push" (ADMS / iClock)**. Pilot unit: eSSL X2008, platform
ZMM200_TFT, firmware 8.0.4.2, Push Service 2.0.36 (2026-10-24).

## Design: vendor-neutral core, one driver per device family

```
device ──(vendor protocol)──► driver ──► AttendanceEvent ──► rules ──► StaffShift
```

- **Driver** (`apps/biometric/drivers/<code>.py`) is the only vendor-specific code: identify the
  device, answer its handshake, parse uploads into plain punches, render generic commands into the
  device's own text. Registered in `drivers/__init__.py`.
- **Core** never looks at vendor formats: store punch → match staff → shop rules → shift.

| Driver | Transport | Status |
|---|---|---|
| `zk_adms` | Device pushes over plain HTTP to `/iclock/*` (eSSL, ZKTeco and other ZK-platform brands) | built |
| `zk_lan` | Print agent on the counter PC reads the device over the LAN (TCP 4370) | later |
| `csv_import` | Admin uploads a device export | later |
| `hik_isapi` | Hikvision face terminals push events | later |

## Settings: three layers

| Layer | Model | Set by | Holds |
|---|---|---|---|
| Global | `DeviceProfile` | Superadmin (§ Ops API / `/superadmin/biometric`; Django admin as fallback, same validation) | Driver + protocol settings as data: handshake lines, command templates, poll/retry timings, online window |
| Shop | `AttendanceSettings` | Owner / manager | Business rules: double-tap window, max shift length. Time zone = `Tenant.timezone` |
| Device | `AttendanceDevice` | Shop admin (claim), superadmin | Serial, branch, profile, `overrides` (any profile key), status |

Effective device settings = driver defaults ← `profile.settings` ← `device.overrides` (deep merge;
`options` and `commands` merge by key, a `null` value removes a key). A firmware quirk is fixed
by editing a profile or one device's overrides — no deploy.

### `zk_adms` settings keys (defaults in `drivers/zk_adms.py`)

```
options: {key: template}          # handshake lines, in this order:
  Stamp={att_stamp}  OpStamp={op_stamp}  ErrorDelay=30  Delay=30
  TransTimes=00:00;14:05  TransInterval=1  TransFlag=1111000000
  Realtime=1  Encrypt=0  ServerTime={server_time}
commands: {kind: template}        # see Commands
line_ending: "\r\n"
upload_reply: "OK"
commands_per_poll: 1              # csap-erp: several per poll made bulk queries skip records
command_resend_seconds: 120       # a "sent" command with no ack is re-sent after this…
command_max_attempts: 3           # …then expires, so it never blocks the queue
online_window_seconds: 600
log_heartbeats: false             # also log empty getrequest polls in DeviceRequestLog
```

Placeholders: `{sn}`, `{att_stamp}`, `{op_stamp}`, `{server_time}` (shop local
`YYYY-MM-DD HH:MM:SS`), `{tz_hours}` (e.g. `5.5`), `{tz_minutes}` (e.g. `330`). Command
placeholders are listed under Commands.

## Models

```
DeviceProfile {                     # global
  id, code (slug, unique), name, driver: "zk_adms",
  settings: object, is_default: bool (one per driver), notes, created_at, updated_at
}

AttendanceSettings {                # one per shop, created on first read
  tenant (1:1), double_tap_seconds: int = 120 (10–1800), max_shift_hours: int = 16 (4–24)
}

AttendanceDevice {
  id: UUID
  tenant: FK | null                 # null = pending (unclaimed)
  branch: FK | null                 # shifts get this branch; null = shop default branch
  profile: FK DeviceProfile
  serial_number: string             # UNIQUE across all shops, stored upper-case
  label: string
  status: "pending" | "active" | "disabled"
  overrides: object
  claimed_at, apply_from: datetime | null   # punches before apply_from are kept as "history"
  last_seen_at, last_ip, info: object (pushver, firmware, user/fp/log counts from the device)
  att_stamp, op_stamp: string       # upload cursors echoed in the handshake
  last_punch_at, created_at, updated_at
}

DeviceUser {                        # users the device reported (no fingerprints)
  device FK, device_user_id: string, name, last_seen_at     # unique (device, device_user_id)
}

AttendanceEvent {                   # one punch, tenant-scoped
  id, tenant, device: FK | null, device_serial, device_user_id: string
  punch_at: datetime (UTC)          # device local time read in the shop time zone
  status_code, verify_code: int | null, work_code: string   # raw device codes, kept not used
  user: FK | null
  status: "pending" | "applied" | "unlinked" | "duplicate" | "out_of_order" | "history" | "rejected"
  action: "in" | "out" | ""
  shift: FK StaffShift | null
  detail: string, raw: string, processed_at, created_at, updated_at
  unique (device_serial, device_user_id, punch_at)
}

DeviceCommand {
  id: bigint (the wire id in "C:<id>:…"), device FK, kind, payload: object, wire: string
  status: "queued" | "sent" | "done" | "failed" | "expired"
  attempts, sent_at, done_at, return_code, created_by FK | null, created_at
}

DeviceRequestLog {                  # 7-day debug log; template data never stored
  device FK | null, serial, method, path, query, body (≤ 4 KB), response_status,
  response_body (≤ 1 KB), ip, created_at
}
```

`User.biometric_ref` is the staff member's **device user ID** for the whole shop (same ID on every
device of the shop). Unique per shop when set (DB constraint).

## Rules

- **Never store fingerprint or face templates.** Template uploads (`FP …`, `TMP=`, BIODATA) are
  acknowledged and dropped; the request log redacts them. Templates stay on the device (DPDP).
- **Device identity = serial number.** Unknown serial → a `pending` device row (max 200 pending,
  serial `^[A-Za-z0-9_-]{4,40}$`) and HTTP 403; the device keeps its punches until it is claimed.
  `disabled` devices, devices of a shop without `hr.biometric` → 403.
- **Per-IP rate limit** on `/iclock/*` (`MEELMATE_THROTTLE_RATES["iclock"]`, default `240/min`).
- **Punch rule = toggle** (pilot choice 2026-10-24): for a linked staff member, a punch opens a
  shift if none is open, otherwise closes it. Device in/out key codes are stored, not used.
  - Within `double_tap_seconds` of that person's last applied punch → `duplicate`.
  - Not after their last applied punch / open shift start → `out_of_order` (never re-pairs history).
  - Open shift older than `max_shift_hours` → closed at its own start time with note
    "Auto-closed: no clock-out punch", and this punch opens a new shift.
  - Inactive staff → `rejected`. Punch more than 10 min in the future → `rejected` (device clock).
  - Before the device's `apply_from` (claim time) → `history`: kept, never applied.
- **Linking:** setting a staff member's device ID replays that shop's `unlinked` punches for that ID
  (oldest first) through the same rules.
- Punches are processed in the upload request (no background loop needed).
- Every staff device-ID change and device claim/release is audited.

## Device protocol — `zk_adms` (`/iclock/…`, plain HTTP, outside `/api/v1/`)

Paths accept an optional `.aspx` suffix and no trailing slash. Responses are `text/plain`.

| Request | Meaning | Reply |
|---|---|---|
| `GET /iclock/cdata?SN=&options=all&pushver=` | Handshake | `GET OPTION FROM: {SN}` + option lines |
| `POST /iclock/cdata?SN=&table=ATTLOG&Stamp=` | Punches: `PIN⇥YYYY-MM-DD HH:MM:SS⇥status⇥verify⇥workcode…` per line | `OK` |
| `POST /iclock/cdata?SN=&table=OPERLOG&OpStamp=` | `USER PIN=…⇥Name=…` lines update `DeviceUser`; `FP …` lines dropped | `OK` |
| `POST /iclock/cdata?SN=&table=<other>` | Photos / templates / unknown | `OK` (dropped) |
| `GET /iclock/getrequest?SN=&INFO=` | Heartbeat + command poll; `INFO` = firmware,users,fps,logs,ip,… | `OK` or `C:<id>:<command>` |
| `POST /iclock/devicecmd?SN=` | Command results: `ID=<id>&Return=<code>&CMD=…` per line (`Return=0` = success) | `OK` |

Stamps from uploads are saved as `att_stamp` / `op_stamp` and echoed in the next handshake.

### Commands

Generic kinds, rendered from `settings.commands` (values are sanitised: no tab/CR/LF, names
≤ 24 chars):

| Kind | Default template | Payload |
|---|---|---|
| `check` | `CHECK` | — |
| `info` | `INFO` | — |
| `reboot` | `REBOOT` | — |
| `query_users` | `DATA QUERY USERINFO` | — (queued on claim) |
| `push_user` | `DATA UPDATE USERINFO PIN={pin}\tName={name}\tPri=0\tPasswd=\tCard=\tGrp=1\tTZ=0000000000000000\tVerify=0` | `{pin, name}` |
| `fetch_logs` | `DATA QUERY ATTLOG StartTime={start}\tEndTime={end}` | `{start, end}` shop-local |

Queue: oldest `queued` (or `sent` with no ack after `command_resend_seconds`) first,
`commands_per_poll` at a time; after `command_max_attempts` sends → `expired`. Acks are matched
by id **and** device.

## Shop API (`/api/v1/biometric/`)

All need `hr.biometric`. Read = `Cap.SHIFTS_READ_ALL`, write = `Cap.STAFF_MANAGE` (owner/manager).

| Method | Path | Body / query | Notes |
|---|---|---|---|
| GET | `devices/` | — | `AttendanceDeviceRow[]` |
| POST | `devices/` | `{serial_number, label?, branch_id?}` | Claims a pending device or registers one that has not connected yet. 409 `serial_taken` if another shop has it. Queues `query_users` |
| PATCH | `devices/<id>/` | `{label?, branch_id?, status?: "active"\|"disabled"}` | |
| DELETE | `devices/<id>/` | — | Releases the device back to `pending`; its punches stay with the shop → `{id, released: true}` |
| POST | `devices/<id>/commands/` | `{kind: "check"\|"reboot"\|"query_users"\|"push_staff"\|"fetch_logs", from?, to?}` | `push_staff` = one `push_user` per linked active staff. 201 `{queued: n}` |
| GET | `devices/<id>/commands/` | — | last 50 |
| GET | `devices/<id>/users/` | — | `DeviceUser[]` |
| GET/PATCH | `settings/` | `{double_tap_seconds?, max_shift_hours?, work_start?, work_end?, late_grace_minutes?, half_day_minutes?}` | Work hours: § Work hours |
| PUT | `staff/<user_id>/hours/` | `{work_start: "HH:MM" \| null, work_end: "HH:MM" \| null}` | Per-staff shift times (§ Work hours) → `{staff}` |
| GET | `staff/` | — | `AttendanceStaff[]` |
| PUT | `staff/<user_id>/` | `{device_user_id: string \| "", consent?: bool}` | See § Staff consent. 409 `device_id_taken`, 400 `consent_required`. Replays unlinked punches → `{staff, replayed}` |
| GET | `events/` | `?status=&device=&user=&from=&to=` (shop dates, max 31 days) | newest first, paginated |

```
AttendanceDeviceRow {
  id, serial_number, label, status, branch: {id, code, name} | null, profile: {code, name},
  online: bool, last_seen_at, last_ip, last_punch_at, claimed_at, info: object,
  pending_commands: int
}

AttendanceStaff {
  id, username, role, is_active, device_user_id: string,
  consent_at: datetime | null,           # active consent (null = never given or withdrawn)
  work_start: "HH:MM" | null, work_end: "HH:MM" | null   # own shift times; null = shop default
}
```

## Staff consent (DPDP) — added 2026-10-27

A fingerprint is personal data. Before a staff member gets a device ID, the owner/manager records
that the person agreed. MeelMate never sees the fingerprint (it stays on the device); the consent
record says who agreed, when, and who recorded it.

```
StaffBiometricConsent {             # apps.biometric, tenant-scoped, one row per staff member
  tenant, user (1:1), given_at: datetime, recorded_by: FK User | null,
  withdrawn_at: datetime | null      # null = active
  created_at, updated_at
}
```

`PUT staff/<user_id>/` rules:

| Body | Result |
|---|---|
| `{device_user_id: "7", consent: true}` | Records consent (if not already active), sets the ID |
| `{device_user_id: "7"}` and consent already active | Sets the ID |
| `{device_user_id: "7"}` and no active consent | 400 `consent_required` — "Tick that the staff member agreed to use their fingerprint" |
| `{device_user_id: "7", consent: false}` | 400 `validation_error` — an ID needs consent |
| `{device_user_id: ""}` | Clears the ID; consent unchanged |
| `{device_user_id: "", consent: false}` | Clears the ID and withdraws consent (`withdrawn_at = now`) |
| `{device_user_id: "", consent: true}` | Records consent (if not already active), no ID yet; the ID can follow without `consent` |

- One transaction: a bad (400) or taken (409) ID records no consent. The ID format is checked
  before consent, then consent, then "taken". `consent: true` while consent is already active keeps
  the first `given_at` (no new audit row).
- Giving consent again after a withdrawal reuses the row: `given_at = now`, `withdrawn_at = null`.
- Staff linked before 2026-10-27 have no consent row: punches keep working (no change to live
  shops); the Admin screen shows "Consent not recorded" with a one-tap "Record consent"
  (`PUT` with the same ID and `consent: true`).
- Audit: `biometric.staff_consent` (`given` / `withdrawn`) next to `biometric.staff_device_id`.

## Work hours (late / early / half day) — added 2026-10-27

Used by the attendance day view (`staff-shifts.md` § Attendance day view). Additive storage in
this app (migration `biometric 0004`): new nullable / defaulted columns on `AttendanceSettings`
and a new table, so reverting the code leaves nothing broken.

```
AttendanceSettings += {
  work_start: time | null, work_end: time | null,   # shop default shift; null = no late / early
  late_grace_minutes: int = 0,                      # 0–120
  half_day_minutes: int | null                      # 60–720; null = no half days
}

StaffWorkHours {                    # tenant-scoped, one row per staff member with own times
  tenant, user (1:1), work_start: time, work_end: time, created_at, updated_at
}
```

- API times are shop-local `"HH:MM"` (24 h; `"09:00:00"` / `"9am"` → 400). `work_start` and
  `work_end` are set together or both `null` → else 400 `validation_error`. Equal times → 400 (also
  a DB check on `StaffWorkHours`). `work_end` < `work_start` = ends the next day (night shift).
- `settings/` PATCH checks the pair on the **result**: sending only `work_end` is fine while
  `work_start` is already set; `work_start: null` alone while `work_end` is set → 400.
- `PUT staff/<id>/hours/`: both keys required (missing → 400); both `null` deletes the person's row
  (back to the shop default). → `{staff: AttendanceStaff}`. 404 for staff of another shop.
- The report reads these for every shop (without creating rows); a shop without `hr.biometric`
  simply has no rules → no late / early / half day (rules stored earlier are ignored while the
  module is off).
- Revert safety: `late_grace_minutes` keeps a DB-level `DEFAULT 0`, so code from before 0004 can
  still create `AttendanceSettings` rows (punch processing does on a shop's first punch).
- Audit: `biometric.settings_update` (existing; changed keys) and `biometric.staff_hours`
  (before / after `work_start` / `work_end`, `""` = none; no row when nothing changed).

## Ops / superadmin API (`/api/v1/ops/biometric/`) — added 2026-10-27

Platform superuser only (`IsPlatformSuperuser`). Web: `/superadmin/biometric`. Django admin stays
as a fallback. Every write is audit-logged (`ops.biometric.*`, tenant = the device's shop when it
has one): `device_claim` (new shop), `device_release` (old shop), `device_update` (changed fields,
before/after), `device_delete`, `device_command`, `profile_create` / `profile_update` /
`profile_delete` (no tenant).

| Method | Path | Body / query | Notes |
|---|---|---|---|
| GET | `devices/` | `?status=pending\|active\|disabled&q=` (`q` = serial / label / shop code) | `OpsDeviceRow[]`, pending first then shop code, max 500 |
| GET | `devices/<id>/` | — | `OpsDeviceDetail` |
| PATCH | `devices/<id>/` | `{tenant_id?, branch_id?, profile_code?, overrides?, label?, status?}` | Rules below |
| DELETE | `devices/<id>/` | — | Only a `pending` device with no shop (junk / test serials) → `{id, deleted: true}`; else 409 `device_in_use` |
| GET | `devices/<id>/log/` | `?limit=` (default 100, max 300; larger is cut to 300; not a whole number ≥ 1 → 400) | `DeviceRequestLog` rows `{id, created_at, serial, method, path, query, body, response_status, response_body, ip}`, newest first (bodies already redacted) |
| GET | `devices/<id>/commands/` | — | last 50 (`CommandSerializer`) |
| POST | `devices/<id>/commands/` | `{kind: "check"\|"info"\|"reboot"\|"query_users"}` | Only for a device in a shop (`active`), else 400 `validation_error`; 201 `{queued: 1}` |
| GET | `profiles/` | — | `OpsProfile[]` (by driver, code) |
| POST | `profiles/` | `{code, name, driver, settings?, notes?, is_default?}` | 201 `OpsProfile`. `code` slug, unique (400 `details.code`); `driver` must be a built driver. `is_default: true` makes it the driver's default (the old default is cleared in the same transaction) |
| PATCH | `profiles/<id>/` | `{name?, settings?, notes?, is_default?}` | `code` and `driver` can't change (sent with a different value → 400; same value ignored). `is_default: true` flips the default to this profile; `is_default: false` on the default → 400 (make another profile the default instead) |
| DELETE | `profiles/<id>/` | — | Only when no device uses it and it is not the default → `{id, deleted: true}`; else 409 `profile_in_use` |

Device PATCH rules (all in one transaction; a refused field changes nothing):

- `tenant_id` (UUID) on a device with no shop → claim for that shop, same as the shop claim
  (`claim_device`: `active`, `claimed_at = apply_from = now`, queues `query_users`). 404 when the
  shop doesn't exist (the platform / ops tenant counts as not existing). Allowed while the shop has
  `hr.biometric` off; the row then says `feature_on: false` and the device stays refused until the
  module is on. `branch_id` and `label` in the same body apply to the claim.
- `tenant_id` on a device already in **another** shop → 409 `release_first` (punches stay with the
  old shop; release, then assign). Same shop → no-op.
- `tenant_id: null` → release to `pending` (`release_device`; the shop keeps its punches).
- `branch_id` must be an active branch of the device's shop (after any `tenant_id` change), else
  400; `null` = shop default branch. Not allowed on a device with no shop (also not together with
  `tenant_id: null`).
- `profile_code` → 400 when unknown or of another driver than the current profile.
- `overrides` must be an object that passes the driver's `validate_settings` (below); `{}` clears.
- `status` `active` / `disabled` only for a device in a shop (`pending` is set by releasing).

Settings validation (`driver.validate_settings(obj) -> list[str]` errors, used by profile
`settings` and device `overrides`): top-level keys must be keys of the driver `DEFAULTS`;
`options` / `commands` = object of string (or `null`) values, keys `^[A-Za-z][A-Za-z0-9_]{0,31}$`,
values ≤ 300 chars with no CR/LF; `line_ending` ∈ `"\r\n"`, `"\n"`; `upload_reply` string ≤ 16;
`commands_per_poll` 1–20, `command_resend_seconds` 10–3600, `command_max_attempts` 1–20,
`online_window_seconds` 60–86400 (ints); `log_heartbeats` bool; any key may be `null` (= remove).
Whole JSON ≤ 8 KB. Errors → 400 `validation_error` with `details: {field: [messages]}`.

```
OpsDeviceRow = AttendanceDeviceRow + {
  tenant: {id, slug, name, feature_on: bool} | null,
  overrides: object, apply_from, created_at,
  punches_7d: int                    # AttendanceEvent rows for this device, last 7 days
}

OpsDeviceDetail = OpsDeviceRow + {
  effective_settings: object,        # driver defaults ← profile.settings ← overrides
  device_users: int, att_stamp, op_stamp
}

OpsProfile {
  id, code, name, driver, driver_label, settings: object, is_default, notes,
  defaults: object,                  # the driver DEFAULTS, read-only, so the UI shows what's inherited
  device_count: int, created_at, updated_at
}
```

## Test without a device — `biometric_simulate` — added 2026-10-27

`python manage.py biometric_simulate --base-url <url> --serial <SN> [--punch <ID>[@YYYY-MM-DDTHH:MM]]… [--users "7:Anu,8:Rafi"] [--tz Asia/Kolkata] [--yes]`
acts like an eSSL device over plain HTTP: handshake → user upload (OPERLOG) → punches (ATTLOG,
default time = now in the shop zone, given as device local time) → one `getrequest` poll (prints
any queued command and acks it with `Return=0`). Prints each request and reply. Dry by default
when `--base-url` is not `localhost` / `127.0.0.1` / `[::1]`: needs `--yes` to send to a real
server. An unknown serial only becomes a `pending` device (delete it in Superadmin → Biometric);
the command stops after a refused handshake. "Now in the shop zone" = the handshake's
`ServerTime` (the server sends shop-local time); `--tz` is only the fallback when there is none.
Example (dev): `docker compose exec api python manage.py biometric_simulate --base-url
http://localhost:8000 --serial SIMDEV01 --users "7:Anu" --punch 7`.

## Device setup (every device, every shop — same values)

Menu → Comm. → Cloud Server Setting: Server mode ADMS · Enable Domain Name ON · Server address
`api.meelmate.in` (staging: the staging API host) · Port 80 · Proxy OFF. Then Admin → Attendance
devices → add the serial number (Menu → System Info → Device Info).

Caddy serves `/iclock/*` on plain HTTP (old firmware has no TLS); everything else on that host still
redirects to HTTPS (`deploy/Caddyfile.example`). Django exempts `^iclock/` from the SSL redirect.

## Out of this slice

- Status-key punch rule, breaks, rosters, late marks, salary maths (the attendance report +
  CSV is in `staff-shifts.md` § Attendance report, 2026-10-27)
- Deleting users on devices, copying fingerprints between devices
- `zk_lan`, `csv_import`, `hik_isapi` drivers
- Lessons taken from csap-erp's eSSL integration: serial not unique (cross-tenant mix-ups),
  numeric PINs, unsaved OpStamp, unacked commands blocking the queue, processing that needed a
  separate daemon, templates stored and copied — all avoided above.
