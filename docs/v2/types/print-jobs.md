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
  lines: Array<{ name, quantity, seat?, kitchen_note? }>
}
```

## Tenant prefs (software)

```
Tenant.print_bill_on_close: bool   # default true — enqueue BILL on invoice close
Tenant.print_kot_on_send: bool     # default true — enqueue KOT on send-kitchen
```

## API (agent)

- `GET /api/v1/print-jobs/?status=pending` — auth + `X-Tenant-Slug`
- `POST /api/v1/print-jobs/<id>/ack/` — `{ status: "printing"|"printed"|"failed"|"cancelled", error_message?, device_label? }`

## Triggers

- Invoice close → BILL job if `print_bill_on_close`
- Send kitchen → KOT job if `print_kot_on_send`

## Agent

See `docs/v2/types/print-agent.md` + package `print-agent/`.

## Out of this slice

- Multi-printer routing, reprint UI, Bluetooth in agent (transport stub later)
