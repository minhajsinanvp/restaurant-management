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
| Global | `DeviceProfile` | Superadmin (Django admin until the ops UI ships) | Driver + protocol settings as data: handshake lines, command templates, poll/retry timings, online window |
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
| GET/PATCH | `settings/` | `{double_tap_seconds?, max_shift_hours?}` | |
| GET | `staff/` | — | `[{id, username, role, is_active, device_user_id}]` |
| PUT | `staff/<user_id>/` | `{device_user_id: string \| ""}` | 409 `device_id_taken`. Replays unlinked punches → `{staff, replayed}` |
| GET | `events/` | `?status=&device=&user=&from=&to=` (shop dates, max 31 days) | newest first, paginated |

```
AttendanceDeviceRow {
  id, serial_number, label, status, branch: {id, code, name} | null, profile: {code, name},
  online: bool, last_seen_at, last_ip, last_punch_at, claimed_at, info: object,
  pending_commands: int
}
```

## Ops / superadmin (later slice)

Profiles CRUD, all devices across shops (pending list, assign shop/branch/profile/overrides), and
the request log. Until then: Django admin (`/admin/biometric/`).

## Device setup (every device, every shop — same values)

Menu → Comm. → Cloud Server Setting: Server mode ADMS · Enable Domain Name ON · Server address
`api.meelmate.in` (staging: the staging API host) · Port 80 · Proxy OFF. Then Admin → Attendance
devices → add the serial number (Menu → System Info → Device Info).

Caddy serves `/iclock/*` on plain HTTP (old firmware has no TLS); everything else on that host still
redirects to HTTPS (`deploy/Caddyfile.example`). Django exempts `^iclock/` from the SSL redirect.

## Out of this slice

- Status-key punch rule, breaks, rosters, attendance reports, payroll export
- Deleting users on devices, copying fingerprints between devices
- `zk_lan`, `csv_import`, `hik_isapi` drivers; ops API/UI for profiles and devices
- Lessons taken from csap-erp's eSSL integration: serial not unique (cross-tenant mix-ups),
  numeric PINs, unsaved OpStamp, unacked commands blocking the queue, processing that needed a
  separate daemon, templates stored and copied — all avoided above.
