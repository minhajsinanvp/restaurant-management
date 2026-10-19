# Reporting types — MeelMate ERP V2

Owner/manager sales summary. Read-only over Billing + Orders + Tables + Shifts.

Feature key: `reporting.day`

## DayReport (period) — v2

```
DayReport {
  date: string                 # YYYY-MM-DD — end day (compat); same as date_to
  date_from: string            # YYYY-MM-DD inclusive start (tenant TZ)
  date_to: string              # YYYY-MM-DD inclusive end
  timezone: string
  currency_code: string

  branch: {                    # null when scope = all shops
    id: string
    code: string
    name: string
  } | null
  branch_scope: "all" | "branch"

  closed_invoices: int
  sales_total: Decimal         # sum of closed invoice.total in range
  tax_total: Decimal
  subtotal: Decimal

  payments_by_method: {
    cash: Decimal
    upi: Decimal
    card: Decimal
  }
  payments_total: Decimal      # sum of Payment.amount (bill only)
  tips_total: Decimal          # sum of Payment.tip_amount in range

  voids_count: int             # OrderLine status=void in range (by updated_at)
  voids_qty: Decimal           # sum voided line quantities

  shifts_started: int          # StaffShift clocked_in_at in range
  shifts_open_now: int         # open shifts *now* (scoped)
  shift_hours: Decimal         # closed shifts only; hours in range window

  open_orders: int             # snapshot *now* (not historical)
  occupied_tables: int         # snapshot *now*
  low_stock_count: int         # snapshot *now* — qty <= reorder
  low_stock_sample: string[]   # up to 5 names

  top_items: Array<{           # up to 10 by qty from closed invoice lines
    name: string
    quantity: Decimal
    revenue: Decimal
  }>
}
```

## Branch scope

| Query | Meaning |
|-------|---------|
| (omit) or `branch=all` | Entire tenant |
| `branch=<uuid>` | That branch id |
| `branch=<code>` | Active branch by code (e.g. `main`) |

Does **not** use `X-Branch-Id` for filter — report scope is explicit so Admin **Use** shop does not silently change numbers. Live floor snapshots (`open_orders`, `occupied_tables`, `shifts_open_now`, `low_stock_count`) use the same scope.

Invoices / payments / invoice lines filter on `Invoice.branch`. Voids on `Order.branch`. Shifts on `StaffShift.branch`. Low stock on `StockItem.branch`.

## API

- `GET /api/v1/reporting/day/` — auth + tenant required  
  - `?date=YYYY-MM-DD` — single day (default = today in tenant TZ)
  - `?from=YYYY-MM-DD&to=YYYY-MM-DD` — inclusive range (overrides `date`)
  - If only `from` or only `to`, the other defaults to that day
  - Max span: **93 days** (inclusive)
  - `from` must be ≤ `to`
  - `?branch=` — see Branch scope
- `GET /api/v1/reporting/staff/` — per-staff orders, sales, tips and money collected; same params as `day/`, totals reconcile with it (see **staff-sales.md**)
- `GET /api/v1/reporting/staff/me/` — the caller's own row for today, all branches (`Cap.ORDERS_READ`; staff-sales.md)

## UI

Admin app `/reports`:
- **Branch** select: **All shops** · each active branch
- **From** / **To** date pickers (load on change)
- Presets: **Today** · **Yesterday** · **Last 7 days** · **This month**
- Panels: Sales · Payments (+ tips) · Floor now · Voids · Shifts · Low stock · Top items
- **Download CSV** — summary + top items  
  (`meelmate-report-FROM_TO.csv` or `meelmate-day-DATE.csv` when single day; branch code in filename when scoped)

## Out of this slice

- Print day sheet, server-side CSV endpoint, daily breakdown series chart, waste COGS % of sales

Low-stock alert contract: `docs/v2/types/low-stock-alerts.md`.
