# Day close (till session, X / Z report)

App: `backend/apps/cashdesk` · Base: `/api/v1/cashdesk/` · UI: POS **Day** (`/pos/day`), Admin **Day close** (`/admin/day-close`).

## Model
- **CashSession**: one OPEN session per branch (DB constraint).
  - Fields: `terminal_label` (info only), `business_date`, `status` (`open` | `closed`).
  - Opening: `opened_by`, `opened_at`, `opening_float`.
  - Closing: `closed_by`, `closed_at`, `counted_cash`, `denominations` (`{"500": 4}`), `expected_cash`, `variance` (counted − expected).
  - Controls: `variance_approved_by`, `force_closed`, `force_close_reason`, `notes`.
- **CashMovement**: petty cash `pay_in` | `pay_out` with `amount`, `reason` (≥3 chars) and `created_by`.
- **ZReport**: one per session. Numbered per branch (1, 2, 3 …) and stores `snapshot` JSON. **Immutable**: `save()` on an existing row and `delete()` raise, so a reprint is always identical.

## Business date
`business_date = local(opened_at) − Tenant.day_end_hour` (business-day.md, 2026-11-15).
- Uses the tenant timezone.
- Default 05:00: a session opened at 01:30 on the 14th counts for the 13th.
- Per shop: Admin › Shop profile › Business day, or Superadmin › POS screen. Reports, Orders,
  Bills and Expenses use the same day since 2026-11-15, so a night's Reports total matches its Day close.

## Expected cash
`opening_float + cash payments + cash tips + pay-ins − pay-outs − cash refunds − cash expenses`
- Window: [`opened_at`, `closed_at` or now].
- Covers payments on this branch's non-void bills.
- Cash refunds = `fiscal.CreditNote` with `refund_method=cash` issued in the window on this branch (`issued_at`), counted only when `apps.fiscal` is installed (zero otherwise). `fiscal` is installed, so refunds do subtract; covered by `test_cash_refunds_subtract_from_expected_cash` (UPI/card refunds appear under `refunds` but don't touch expected cash).
- Cash expenses (2026-11-15, expenses.md § Day close effect) = active **cash** entries of the
  Expenses book linked to this session (`Expense.cash_session`, set when the entry is saved while
  the till is open; the till row is locked so a save and a close never cross). Their own line
  `cash.expenses_cash`, not pay-outs. A cancelled entry drops out at once. UPI entries never touch
  expected cash. `apps.cashdesk.services.lock_open_session` is the hook the Expenses book uses.

## Endpoints
Till endpoints need `Cap.BILLING_WRITE`. Report endpoints need `Cap.REPORTING_READ`. All use the request branch (`X-Branch-Id`, else the default branch).

| Method | Path | Notes |
|---|---|---|
| GET | `sessions/current/` | `{ session: CashSession \| null, business_date_today, day_cutoff_hour, branch }`. While open, `expected_cash`/`variance` are null (blind). |
| POST | `sessions/open/` | `{ opening_float, terminal_label?, notes? }` → 201 CashSession. Returns 409 if one is already open. |
| POST | `sessions/current/movements/` | `{ kind: pay_in\|pay_out, amount, reason }` → 201 |
| GET | `sessions/current/x-report/` | Live report (no lock). For non-managers, `cash.expected_cash = null` and `cash_hidden: true`. |
| POST | `sessions/current/close/` | `{ counted_cash, denominations?, notes?, force?, force_reason? }` → 201 ZReport (see below) |
| GET | `z-reports/?from=&to=&branch=&page=&page_size=` | List rows `{id, number, business_date, branch, currency_code, created_at, summary}`. `meta: {page, page_size, total}`. |
| GET | `z-reports/<id>/` | ZReport (same fields) with `snapshot` |

`currency_code` is in every X/Z payload (`snapshot.currency_code`, frozen from the session) and on each Z list row
(from the snapshot, falling back to the session) — clients format money with it, never a hardcoded ₹.

### Close rules (in order)
1. **Open bills block**: 409 `open_bills` with `error.details.open_bills = [{id, number, total, created_at}]`. A manager may resend with `force: true` and `force_reason` (≥3 chars).
   - A cashier sending `force` → 403 `role_forbidden`.
2. **Blind count**: the client sends `counted_cash` without seeing expected.
3. **Variance**: if `|variance| > CASHDESK_VARIANCE_THRESHOLD` (default 100.00), approval `cash_variance` is needed.
   - A cashier gets 403 `manager_approval_required` (message never reveals expected). They retry with `X-Manager-Approval` — the token must be bound to this session (`object_type: "CashSession"`, `object_id` = session id); unbound or other-session tokens → 403.
   - Owners/managers self-approve.
4. Writes the Z report and audit `cashdesk.session.close` (variance, approver, force info).
5. Enqueues `PrintJob(kind=z_report)` (snapshot + `local_times`) for the print agent (print-jobs.md).

## Report body (X and Z `snapshot`)
```
{ kind: "x"|"z", number?, generated_at, timezone, currency_code, shop{name,slug}, branch{id,code,name},
  session{id,business_date,terminal_label,opened_at,opened_by,period_end},
  sales{bills, subtotal, discount_total, discounted_bills, item_discount, no_charge, no_charge_lines,
        service_charge_total, packing, tax_total, round_off_total, net_sales,
        tax_by_rate[{rate,taxable,cgst,sgst,igst,tax}]},
  payments{cash|upi|card:{amount,tips,count}}, payments_total,
  refunds{cash|upi|card:{amount,count}}, refunds_total,
  voids{lines, quantity, value, cancelled_orders},
  cash{opening_float, cash_sales, cash_tips, pay_ins, pay_outs, cash_refunds, expenses_cash, expected_cash},
  cash_movements[{kind,amount,reason,by,at}], open_bills_count, open_bills[], open_orders_count,
  expenses{cash:{amount,count}, upi:{amount,count}, total, count},
  expense_rows[{number,type,method,amount,paid_to,by,at}],
  close?{closed_at, closed_by, counted_cash, denominations, expected_cash, variance,
         variance_approved_by, force_closed, force_close_reason, force_approved_by, notes} }
```
Money values are strings with 2 decimals.
- `subtotal` is gross; `discount_total` = bill discounts; `item_discount` = percent/fixed item
  discounts; `no_charge` = complimentary value, `no_charge_lines` = count of nc lines;
  `discounted_bills` = bills with a bill or item discount (line-discounts.md). Z reports issued
  before these keys keep their snapshot (agent prints the old "Discounts (n bills)" row).
- `packing` = Σ `packing_charge_amount` of the closed bills (packing-charge.md; already inside
  taxable / net sales). The agent prints a "Packing charge" row after "Service charge" only when
  it is > 0; older snapshots have no key.

- `expenses_cash`, `expenses`, `expense_rows` (2026-11-15, expenses.md): cash = entries linked to
  the session, UPI = the branch's UPI entries saved in the session window; active only; a salary
  row shows type "Salary" without a name. Older snapshots have none of these keys. The **Z print
  job** folds cash expenses into `cash.pay_outs` + `cash_movements` (`pay_outs_include_expenses:
  true`) so print apps ≤ 1.2.7 print a slip that adds up (print-jobs.md § Z_REPORT payload).
- Web: show "Expenses (cash)" as its own line under Pay-outs and list `expense_rows`.

## Audit actions
`cashdesk.session.open` · `cashdesk.pay_in` · `cashdesk.pay_out` · `cashdesk.session.close`
