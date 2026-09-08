# Reporting types — MeelMate ERP V2

Owner/manager day summary. Read-only over Billing + Orders + Tables.

Feature key: `reporting.day`

## DayReport

```
DayReport {
  date: string                 # YYYY-MM-DD in tenant timezone
  timezone: string
  currency_code: string

  closed_invoices: int
  sales_total: Decimal         # sum of closed invoice.total
  tax_total: Decimal
  subtotal: Decimal

  payments_by_method: {
    cash: Decimal
    upi: Decimal
    card: Decimal
  }
  payments_total: Decimal

  open_orders: int             # open|in_kitchen|ready|served
  occupied_tables: int

  top_items: Array<{           # up to 10 by qty from closed invoice lines
    name: string
    quantity: Decimal
    revenue: Decimal
  }>
}
```

## API

- `GET /api/v1/reporting/day/` — auth + tenant required  
  - Query: `?date=YYYY-MM-DD` (optional; default = today in tenant TZ)

## UI

Admin app `/reports`:
- Date picker (loads on change) + **Today** / **Yesterday**
- **Download CSV** — summary + top items (`meelmate-day-YYYY-MM-DD.csv`)

## Out of this slice

- Date *range*, shifts, tips, voids report, print day sheet, server-side CSV endpoint
