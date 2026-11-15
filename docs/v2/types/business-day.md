# Business day — MeelMate ERP V2

2026-11-15. Asked for Mazak (open until ~01:00): "all bills in 12:01 am is considered in next day
but it's not right". Decided: **the day ends at 5 am**, one rule for every screen.

## Rule

A shop's business day runs from `Tenant.day_end_hour` (shop time zone) to the same hour the next
morning. Default **5** (05:00). Allowed 0 (midnight) .. 8.

- 13 Nov 21:00, 14 Nov 00:30, 14 Nov 04:59 → business day **13 Nov**.
- 14 Nov 05:00 → **14 Nov**.
- "Today" at 14 Nov 01:00 is **13 Nov**.

Before this, Day close used 05:00 (`settings.CASHDESK_DAY_CUTOFF_HOUR`) but Reports, Orders,
Bills, Expenses, Top sellers and printer roll use split at midnight, so a night's Reports total
didn't match its Day close.

## Helper (`apps/core/business_day.py`)

```
day_end_hour(tenant) -> int              # 0..8, else 5
business_date_for(tenant, at=None) -> date
business_today(tenant) -> date
day_start(tenant, day) -> datetime       # day at day_end_hour, shop tz
day_bounds(tenant, from, to=None)        # inclusive (start, end) for __gte / __lte
day_window(tenant, from, to=None)        # half-open [start, end) for __gte / __lt
hour_order(tenant) -> list[int]          # 5..23, 0..4 (Sales by hour)
```

`cashdesk.services.business_date_for` now delegates here (Day close, takeaway tokens, promoted
items' "until day end", demo data).

## Uses the business day

| Area | Where |
|---|---|
| Reports (day / range, compare, cards, slow items, Print statement, CSV) | `reporting.services._day_bounds` / `resolve_report_period` (all report modules share them) |
| Sales by hour | `by_hour` rows come in business-day order (05 .. 23, 00 .. 04); web `activeHours` works on row order |
| Orders history, Staff sales, Service speed, Item profit, Promoted items | same report helpers |
| Bills list `from` / `to` (`/billing/invoices/`) | `billing.selectors` |
| POS ★ Top sellers (last 30 days) | `billing.selectors.top_sold_menu_items` |
| Expenses (today, cashier window, report, by day) | `expenses.services.shop_today / local_date / day_bounds` |
| Printer roll use per day | `printjobs.printer_health.paper_use` |
| Waste list `from` / `to` | `inventory.selectors._day_bounds` (was the server's time zone) |
| Day close, tokens, promoted "until day end" | via `business_date_for` / `day_end_hour` |

## Stays on the calendar date (on purpose)

- The printed bill's date and time, invoice numbers, financial year (`fiscal.numbering`).
- GST / credit-note registers (`fiscal.selectors`), the audit log.
- Staff attendance, shifts, biometric punches (their own next-day clock-out rule).
- Reservations (a booking's date).

## API

- `Tenant.day_end_hour` PositiveSmallInteger, `default=5`, `db_default=5` (core.0042; old code
  keeps working after a revert).
- `GET /api/v1/tenant/me/` and `GET /api/v1/tenant/settings/` → `day_end_hour`.
- `PATCH /api/v1/tenant/settings/ { day_end_hour }` (owner / manager, gated by
  `settings.shop_profile`): whole hour 0..8 (int or digit string; never a boolean) else 400
  `validation_error` `details.day_end_hour`. Audited `tenant.settings.update` before / after.
- Superadmin: `GET|PATCH /api/v1/ops/tenants/<id>/pos-screen/` also carries `day_end_hour`
  (same rule), audited `tenant.settings.update`.
- `GET /cashdesk/sessions/current/` → `day_cutoff_hour` = the shop's hour.

## Web

- `tenantLocale` caches `day_end_hour` from `/tenant/me/`; `tenantDayEndHour()` (default 5).
- `datetime.businessTodayYmd()` / `businessTodayDate()`; `DateRangePicker getToday` on Reports,
  Orders › All orders and Expenses › Report (attendance pickers keep the calendar).
- Admin › Shop profile › **Business day** (Day ends at 12 am .. 8 am, saves on change).
- Superadmin › shop › POS screen › **Business day ends at**.

## Effect on old data

Nothing stored changes. Reports are computed from bill times, so after the update old nights
regroup: bills made between 00:00 and 04:59 move to the night before (Mazak, 1–14 Nov: 9 bills,
₹3,720). Month totals don't change. Closed Z reports are saved snapshots and already used 05:00.
