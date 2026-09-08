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

## Tenant prefs (software)

```
Tenant.print_bill_on_close: bool   # default true — enqueue BILL on invoice close
Tenant.print_kot_on_send: bool     # default true — enqueue KOT on send-kitchen
```

## API (agent later)

- `GET /api/v1/print-jobs/?status=pending` — auth + tenant
- `POST /api/v1/print-jobs/<id>/ack/` — `{ status: "printed"|"failed"|"cancelled", error_message?, device_label? }`

## Triggers (software now)

- Invoice close → BILL job if `print_bill_on_close` (payload = receipt)
- Send kitchen → KOT job if `print_kot_on_send` (payload = fired lines)

Jobs sit `pending` until agent exists — safe with no printer.

## Out of this slice

- Agent binary, ESC/POS bytes, multi-printer routing, reprint UI
