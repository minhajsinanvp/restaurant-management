# Print jobs — MeelMate ERP V2

Queue for cafe **print agent** (runs on cafe PC). Web POS never talks to USB/BT.

Feature key: `hardware.print` (agent/device APIs). Enqueue from billing/orders even before agent exists.

## PrintJob

```
PrintJobKind = "bill" | "kot" | "credit_note" | "z_report"
PrintJobStatus = "pending" | "printing" | "printed" | "failed" | "cancelled"

PrintJob {
  id: UUID
  tenant_id: UUID
  kind: PrintJobKind
  status: PrintJobStatus
  payload: object              # see per-kind payloads below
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
  table_label: string                 # "Takeaway" when no table
  kot_type: "new" | "addon" | "cancel"  # addon = order already went to the kitchen
  is_addon: bool                      # kot_type == "addon"
  kot_seq: int                        # 1, 2, 3 … per order (all KOTs incl. cancel)
  sent_at: ISO datetime, sent_at_local: "07:45 PM"   # tenant TZ
  reason: string                      # cancel only (void / cancel reason)
  lines: Array<{ name, quantity ("2", normalised), seat, kitchen_note (max 40), cancelled: bool }>
}
```

- `send_to_kitchen` → `new` for the first send, `addon` when earlier lines were fired
  (or an earlier non-cancel KOT exists).
- Voiding a fired line (`preparing|ready|served`) → `cancel` KOT with that line.
  Cancelling an order → one `cancel` KOT with its fired lines. Pending lines never print.
- All gated by `Tenant.print_kot_on_send`. Older payloads (no `kot_type`) print as a plain KOT.
- Not yet: reduced quantity on a fired line (partial void) does not print a cancel KOT.

### CREDIT_NOTE payload

`fiscal.receipt.build_credit_note_receipt(note)` (credit-notes.md) plus
`issued_at_local`, `timezone`, `shop_name`. Enqueued when a note is issued (not on
idempotent replay) and on `POST credit-notes/<id>/reprint/` (`is_duplicate: true`).
Gated by `Tenant.print_bill_on_close`. `invoice_id` = the original bill.

### Z_REPORT payload

The immutable `ZReport.snapshot` (day-close.md) plus
`local_times { opened_at, period_end, closed_at, generated_at }` (tenant TZ, printer-ready).
Enqueued by `POST cashdesk/sessions/current/close/`. Gated by `Tenant.print_bill_on_close`.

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

- Invoice close / reprint → BILL if `print_bill_on_close`
- Credit note issue / reprint → CREDIT_NOTE if `print_bill_on_close`
- Day close (Z) → Z_REPORT if `print_bill_on_close`
- Send kitchen → KOT (`new`/`addon`) if `print_kot_on_send`
- Void fired line / cancel order → KOT `cancel` if `print_kot_on_send`

Agents older than 0.3.0 print "Unknown job kind" for `credit_note` / `z_report`; update the
cafe agent before relying on them.

## Agent

See `docs/v2/types/print-agent.md` + `print-agent/macos/`.
