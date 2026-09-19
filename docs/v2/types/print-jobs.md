# Print jobs — MeelMate ERP V2

Queue for cafe **print agent** (runs on cafe PC). Web POS never talks to USB/BT.

Feature key: `hardware.print` (agent/device APIs). Enqueue from billing/orders even before agent exists.

## PrintJob

```
PrintJobKind = "bill" | "kot"
PrintJobStatus = "pending" | "printing" | "printed" | "failed" | "cancelled"

PrintJob {
  id: UUID
  tenant_id: UUID
  kind: PrintJobKind
  status: PrintJobStatus
  payload: object              # receipt-shaped (bill) or kot lines (kot)
  invoice_id: UUID | null
  order_id: UUID | null
  client_uuid: UUID | null     # idempotency
  device_label: string         # agent fills which printer
  error_message: string
  printed_at: datetime | null
  created_at / updated_at
}
```

### BILL payload

Same shape as receipt (`docs/v2/types/receipt.md`) — agent maps to ESC/POS.

### KOT payload

```
{
  order_number: string
  table_label: string
  lines: Array<{ name, quantity, seat?, kitchen_note? }>  # kitchen_note max 40 chars
}
```

## PrintAgent (presence / heartbeat)

```
PrintAgent {
  id: UUID
  tenant_id: UUID
  agent_id: slug              # stable per cafe PC, e.g. cafe-main
  device_label: string
  transport: string           # usb | bluetooth | network | …
  os_name: string             # darwin | windows | linux
  agent_version: string
  printer_status: string      # online | …
  meta: object
  last_seen: datetime | null
  is_online: bool             # derived: last_seen within ~45s
}
```

## Tenant prefs (software)

```
Tenant.print_bill_on_close: bool   # default true — enqueue BILL on invoice close
Tenant.print_kot_on_send: bool     # default true — enqueue KOT on send-kitchen
```

## Shop print-agent token (developer / device)

Stable per-tenant secret for the cafe print agent. **Not** a staff DRF `Token` — password changes and staff re-login do **not** rotate it.

```
Tenant.print_agent_token: string | null   # 64 hex chars; unique; mint on provision
```

Header (agent only):

```
Authorization: PrintAgent <print_agent_token>
```

`X-Tenant-Slug` is optional — the token uniquely identifies the shop. If both are sent, they must match.
Staff Admin (shop) does **not** see or mint this token. Platform ops only:

- Superadmin **Printer** (`/superadmin/printer`) — Create / Copy / Rotate / **Confirm** / **Republish**
- Flow: create token → build Mac app → **Confirm** (locks rotate; copy still ok). **Republish** unlocks after a warning modal (old cafe app must be rebuilt).
- `POST /api/v1/ops/tenants/<id>/print-agent-token/` — `{ action: "create"|"rotate"|"confirm"|"republish" }`
- Django admin Tenant: Mint / Rotate (rotate skips confirmed shops)
## API (agent)

- `GET /api/v1/print-jobs/?status=pending` — `PrintAgent` token + `X-Tenant-Slug` (staff Token also ok)
- `POST /api/v1/print-jobs/<id>/ack/` — `{ status: "printing"|"printed"|"failed"|"cancelled", error_message?, device_label? }`
- `POST /api/v1/print-jobs/agent/heartbeat/` — `{ agent_id, device_label?, transport?, os_name?, agent_version?, printer_status?, meta? }`
- `GET /api/v1/print-jobs/agents/` — list agents + `is_online` (staff only)

## Triggers

- Invoice close → BILL job if `print_bill_on_close`
- Send kitchen → KOT job if `print_kot_on_send`

## Agent

See `docs/v2/types/print-agent.md` + `print-agent/macos/` (Windows later under `print-agent/windows/`).

## Out of this slice

- Multi-printer routing, reprint UI, Admin Hardware page UI
- Named printer profiles beyond Food Chow lab defaults (see `print-agent.md`)
