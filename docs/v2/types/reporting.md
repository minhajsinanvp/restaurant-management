# Reporting types — MeelMate ERP V2

Owner/manager sales summary. Read-only over Billing + Orders + Tables.

Feature key: `reporting.day`

## DayReport (period)

```
DayReport {
  date: string                 # YYYY-MM-DD — end day (compat); same as date_to
  date_from: string            # YYYY-MM-DD inclusive start (tenant TZ)
  date_to: string              # YYYY-MM-DD inclusive end
  timezone: string
  currency_code: string

  closed_invoices: int
  sales_total: Decimal         # sum of closed invoice.total in range
  tax_total: Decimal
  subtotal: Decimal

  payments_by_method: {
    cash: Decimal
    upi: Decimal
    card: Decimal
  }
  payments_total: Decimal

  open_orders: int             # snapshot *now* (not historical)
  occupied_tables: int         # snapshot *now*

  top_items: Array<{           # up to 10 by qty from closed invoice lines
    name: string
    quantity: Decimal
    revenue: Decimal
  }>
}
```

## API

- `GET /api/v1/reporting/day/` — auth + tenant required  
  - `?date=YYYY-MM-DD` — single day (default = today in tenant TZ)
  - `?from=YYYY-MM-DD&to=YYYY-MM-DD` — inclusive range (overrides `date`)
  - If only `from` or only `to`, the other defaults to that day
  - Max span: **93 days** (inclusive)
  - `from` must be ≤ `to`

## UI

Admin app `/reports`:
- **From** / **To** date pickers (load on change)
- Presets: **Today** · **Yesterday** · **Last 7 days** · **This month**
- **Download CSV** — summary + top items  
  (`meelmate-report-FROM_TO.csv` or `meelmate-day-DATE.csv` when single day)

## Out of this slice

- Shifts, tips, voids report, print day sheet, server-side CSV endpoint, daily breakdown series chart
