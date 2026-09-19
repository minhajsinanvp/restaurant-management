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
  queued_at: datetime          # eligibility clock; reset on manual retry
  created_at / updated_at
}
```

### Timeout / no backlog dump

```
Tenant.print_job_timeout_seconds: int  # default 15; shop Admin can change (5–600)
```

- Pending/printing jobs older than `queued_at + timeout` auto-**fail** (`Timed out after Ns waiting for printer`).
- Agent `GET …/print-jobs/?status=pending` only returns **still-eligible** pending jobs (expire runs first).
- When the printer comes back online, timed-out slips are **not** reprinted automatically.
- Shop Admin → Printer: Failed (retry one / selected / all) + Completed; timeout setting.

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
  agent_id: slug
  device_label: string
  transport: string
  os_name: string
  agent_version: string
  printer_status: string
  meta: object
  last_seen: datetime | null
  is_online: bool
}
```

## Tenant prefs (software)

```
Tenant.print_bill_on_close: bool
Tenant.print_kot_on_send: bool
Tenant.print_job_timeout_seconds: int   # default 15
```

## Shop print-agent token (developer / device)

Stable per-tenant secret. Ops: Superadmin → Printer (Confirm / Republish). See prior notes.

## API

**Agent**

- `GET /api/v1/print-jobs/?status=pending` — only fresh pending (after expire)
- `POST /api/v1/print-jobs/<id>/ack/`
- `POST /api/v1/print-jobs/agent/heartbeat/` — also expires stale jobs

**Shop staff**

- `GET /api/v1/print-jobs/?status=failed|printed|…`
- `POST /api/v1/print-jobs/<id>/retry/`
- `POST /api/v1/print-jobs/retry/` — `{ ids?: UUID[] }` (omit = all failed, capped)
- `GET|PATCH /api/v1/print-jobs/settings/` — `{ print_job_timeout_seconds }`
- `GET /api/v1/print-jobs/agents/`

## Triggers

- Invoice close → BILL if `print_bill_on_close`
- Send kitchen → KOT if `print_kot_on_send`

## Agent

See `docs/v2/types/print-agent.md` + `print-agent/macos/`.
