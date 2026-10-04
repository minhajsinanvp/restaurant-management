# Receipt preview — MeelMate ERP V2

Browser-printable bill stand-in until thermal + print-agent exist.

Feature key: `billing.pos`

## Receipt

```
Receipt {
  shop_name: string
  shop_code: string          # tenant.slug
  currency_code: string
  invoice_number: string
  status: string
  closed_at: datetime | null
  table_label: string        # from linked order if any
  order_number: string | null
  lines: Array<{
    name: string
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
  }>
  subtotal: Decimal
  tax_amount: Decimal
  total: Decimal
  payments: Array<{
    method: string
    amount: Decimal
    reference: string
  }>
  footer: string             # e.g. "Thank you"
}
```

## API

- `GET /api/v1/billing/invoices/<id>/receipt/` — tenant header; auth preferred

## UI

- POS `/receipt/[invoiceId]` — monospace slip layout + **Print** (`window.print`) + Back to floor
- After bill+close → navigate here (not auto-jump to floor)
- Mobile (`meelmate-app`): Receipt screen after pay+close + **Share** (plain text) + Back to floor

## Later (hardware)

- ESC/POS agent polls `PrintJob` kind=BILL; same payload maps to thermal bytes
