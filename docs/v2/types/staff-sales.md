# Staff sales (waiter-wise orders & money) — MeelMate ERP V2

Asked 2026-10-19: a shop has 2+ waiters, each with their own login (staff.md). The owner wants
to filter orders by waiter, see each waiter's daily orders and sales, and check the money
each person took.

Feature keys: none new. Orders/bills follow their existing caps; the report is `Cap.REPORTING_READ`
(owner/manager), "my day" is `Cap.ORDERS_READ` (floor roles).

## Who is recorded

| Field | Set when | Value |
|---|---|---|
| `Order.taken_by` | `POST /orders/` | the signed-in user (waiter on their phone, or cashier at the counter) |
| `Order.taken_by` (table move to an empty table) | `table_moves` creates the target order | copied from the source order |
| `Invoice.taken_by` | bill made from an order (`create_invoice_from_order`) | the order's `taken_by` (snapshot, never changed later) |
| `Invoice.taken_by` | direct bill `POST /billing/invoices/` | the signed-in user |
| `Payment.received_by` | `POST /billing/invoices/<id>/payments/` | the signed-in user (who took the cash / UPI / card) |

All three are nullable FKs to `core.User` with `on_delete=SET_NULL`. Orders, bills and payments
made before this change stay `null` ("Not recorded"). Offline replays carry the same user's
token, so the replaying user is the one who did it. A replay (same order/bill `client_uuid`,
same payment `idempotency_key`, or an `Idempotency-Key` replay) returns the existing record
and never changes who is recorded. Deactivating a staff member keeps their history.
Only a signed-in member of the shop is recorded (`apps.core.staff_attribution.acting_staff`);
the services refuse a user of another shop.

Sales belong to the person who **took the order**; money belongs to the person who **recorded
the payment**. A waiter who never bills has sales but no money collected; a counter cashier
who bills everyone's tables has collected money but only their own orders' sales.

## Read shapes

```
StaffRef { id: UUID, username: string, role: UserRole }

Order   { …existing, taken_by: StaffRef | null }
Invoice { …existing, taken_by: StaffRef | null }       # list + detail
Payment { …existing, received_by: StaffRef | null }
```

## Filters

- `GET /api/v1/orders/?taken_by=<uuid>|me|none`: combines with the existing filters (`active`, `no_table`, `token`…). `none` = not recorded. A bad UUID → 400 `validation_error` (`details.taken_by`). A UUID that is not a staff member of this shop just matches nothing.
- `GET /api/v1/billing/invoices/?taken_by=<uuid>|me|none`: same rule for bill history (Cap.BILL_HISTORY).

## Report: `GET /api/v1/reporting/staff/`

Cap.REPORTING_READ. Query params are exactly the day report's (reporting.md): `date` or
`from`/`to` (tenant TZ, ≤ 93 days), `branch=all|<uuid>|<code>`.

```
StaffSalesReport {
  date_from: string, date_to: string, timezone: string, currency_code: string
  branch: { id, code, name } | null
  branch_scope: "all" | "branch"
  rows: StaffSalesRow[]          # one per person with any activity in the period (deactivated
                                 # staff included), sorted by sales_total desc, then username;
                                 # then ONE "not recorded" row (user = null), always last, when
                                 # there is unattributed activity
  totals: StaffSalesTotals       # Σ rows
}

StaffSalesRow {
  user: StaffRef & { is_active: bool } | null
  orders: int                    # Order.created_at in range, taken_by = user, status not merged/cancelled (Order.branch)
  cancelled_orders: int          # same, status = cancelled
  bills: int                     # closed invoices, closed_at in range, Invoice.taken_by = user (Invoice.branch)
  sales_total: Decimal           # Σ those invoices' total
  avg_bill: Decimal              # sales_total / bills (0.00 when no bills)
  tips: Decimal                  # Σ Payment.tip_amount on closed invoices, recorded in range, grouped by Invoice.taken_by
  collected: { cash: Decimal, upi: Decimal, card: Decimal }   # Payment.amount, invoice closed, recorded in range, by received_by
  collected_total: Decimal
}

StaffSalesTotals { orders, cancelled_orders, bills, sales_total, tips, collected: {cash, upi, card}, collected_total }
```

Reconciles with the day report for the same period and branch: `totals.sales_total = sales_total`,
`totals.bills = closed_invoices`, `totals.collected = payments_by_method`,
`totals.collected_total = payments_total`, `totals.tips = tips_total`.
Money is returned as strings with 2 decimals (`"0.00"` when nothing), like the day report.

"Activity" = any non-zero count or amount above (a person whose only orders were merged has
no row). Every number is one aggregate query grouped by the FK (`apps/reporting/staff_sales.py`);
people are looked up in this shop only, so an id of another shop's user (should never happen)
is counted in the "not recorded" row and never shown.

## My day: `GET /api/v1/reporting/staff/me/`

Cap.ORDERS_READ (any floor role). Today in the tenant TZ, all branches, the caller's own row only:

```
{ date: string, currency_code: string, row: StaffSalesRow }   # row.user is the caller
```

`row` is always present (zeros when the caller did nothing today). Kitchen logins get 403
(no `Cap.ORDERS_READ`).

## UI

- Admin → Reports: **Staff** panel under the existing panels, same period/branch filters: Staff ·
  Orders · Bills · Sales · Avg bill · Tips · Cash · UPI · Card · Collected, totals row, "Not
  recorded" row last. Included in the CSV download.
- Bill history (Admin and POS, `BillHistory`): each bill shows "Waiter: <username>". Admin
  adds a **Waiter** filter (options from `GET /staff/`, plus "Not recorded").
- POS floor: a **Mine / All** switch that keeps only tables and takeaways whose open order
  was taken by me; the waiter's name on each occupied table / takeaway card. The ticket header
  shows "Waiter: <username>". A "My day" chip (orders · sales) from `/reporting/staff/me/`.

## Out of this slice

- Reassigning an order to another waiter (counter enters an order for a waiter without a phone).
- Waiter name on the printed bill/KOT (needs a print-agent release).
- Refunds/credit notes netted per waiter, tip pooling, commission/incentive rules.
