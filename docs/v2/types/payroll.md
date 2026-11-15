# Payroll — MeelMate ERP V2

2026-11-15. Asked for Mazak (cooks and cleaners with no login, monthly salary, advances), useful
for every shop. Plan page: https://claude.ai/artifact/RLLtcH5pzM8oaNXkgX8k3d. Builds on
`expenses.md` (salary payments) and `staff-shifts.md` (attendance per day). First release =
plan steps 1–3: staff with no login (staff.md § Staff with no login), pay setup, salary sheet.
Later: week off / holidays / leave, tick grid, overtime / late cut.

## Module and rights

- Plan module **`hr.payroll`**, label **Payroll**, area **Team**, `depends_on=("core.staff",)`,
  affects `("Admin › Payroll",)`. Not in any preset except Everything (like `expenses.book`);
  existing shops stay off. Superadmin › shop › Modules switches it.
- Cap **`payroll.manage`** = **owner only** (salary is owner only, 2026-11-01 choice). Every
  `/payroll/` endpoint: module off → 403 `feature_disabled`; not owner → 403 `forbidden`.
- The owner is never on payroll (rows exclude `role=owner`).

## Data (`apps/payroll`)

```
PayRate (TenantAwareModel)            # pay history; the rate on a day = latest effective_from <= day
  user FK core.User (PROTECT, related_name="pay_rates")
  pay_type  "monthly" | "daily" | "hourly"
  amount    Decimal(12,2) >= 0        # per month / per day / per hour
  currency_code char(3)               # tenant.currency_code
  effective_from date
  created_by FK User null
  unique (tenant, user, effective_from)   # saving the same date replaces it

PayAdjustment (TenantAwareModel)      # bonus / cut for one month
  user FK User (PROTECT), month date (1st of month)
  kind "bonus" | "deduction", amount Decimal(12,2) > 0, note char(120) (3..120, required)
  created_by FK User null

PayrollMonth (TenantAwareModel)       # a locked month
  month date (1st), locked_by FK User null, locked_at datetime,
  snapshot JSON  # the sheet rows' earned / basis / bonus / deductions at lock time
  unique (tenant, month)
```

Salary **payments** are not a payroll table: they are Expenses-book entries of the salary type
(`Expense.is_salary=True`, `staff`, `salary_month`). Paying from Payroll creates exactly that
entry (`expenses.services.create_expense`), so Day close cash, vouchers, the Expenses list /
report and the Expenses salary sheet all see it once. Works with the Expenses module off.

Legacy: a staff member with no `PayRate` but an Expenses `StaffSalary` (monthly amount set in
Expenses › Salary sheet) counts as **monthly** at that amount for every day. Saving a pay rate in
Payroll mirrors the staff member's **current** rate into `StaffSalary` (monthly → its amount;
daily / hourly → the `StaffSalary` row is removed), so both sheets agree.

## How a month is worked out

Month M = calendar days 1..last. Per staff member, for every day d of M, `rate(d)` = the
latest PayRate with `effective_from <= d` (else legacy StaffSalary, else none).

- **monthly**: each day with a monthly rate earns `rate.amount / days_in_M`. A full month at one
  rate = exactly the amount. No attendance needed (Mazak). A rate starting 15 Nov pays 15..30 Nov.
- **daily**: days come from the attendance report (`core.shift_report.build_report`, the same
  per-day statuses as Admin › Attendance): `present` / `still_in` = 1 day, `half_day` = ½ day;
  each day earns `rate × that`. Only days up to the shop's today count.
- **hourly**: `worked_seconds / 3600` per day × that day's rate (hours shown to 2 places).
- Daily / hourly with no attendance switched on (`staff.shifts` and `hr.biometric` both off):
  earned 0 and the row says `needs_attendance: true`.
- `earned` = sum, rounded to 2 places. `bonus` / `deductions` = sums of the month's adjustments.
- `paid` = active salary expenses for that staff member with `salary_month = M` (advances
  included). `to_pay = earned + bonus − deductions − paid`, rounded to whole currency units
  (half up); negative = paid ahead (shown "Paid ahead ₹500").
- A **locked** month uses its snapshot for earned / basis / bonus / deductions; `paid` stays live.

## API (`/api/v1/payroll/`)

```
PayrollStaff { id, name, job_title, can_sign_in, role, is_active }
   # name = full_name or the sign-in name
PayRateRow  { id, pay_type, amount, effective_from, created_at, created_by: string }

GET  staff/                 → { currency_code, today, rows: [{ staff: PayrollStaff,
                                 current: PayRateRow|null, legacy_monthly: "15000.00"|null,
                                 history: PayRateRow[] (newest first) }] }
     # active non-owner staff (with or without login), sorted by name

POST rates/  { staff_id, pay_type, amount, effective_from? }   # default: 1st of this month
     → 201 PayRateRow (200 when it replaced the same date)
     400 validation_error details.<field>: staff not found / owner, pay_type, amount
     (0..9999999.99), effective_from more than 12 months back or 1 month ahead
     audit payroll.rate.set { staff, pay_type, amount, effective_from, before }
DELETE rates/<id>/  → 204, audit payroll.rate.delete

GET  sheet/?month=YYYY-MM   (default this month; ±24 months)
     → { month: "2026-11", month_label: "Nov 2026", currency_code, locked: bool,
         locked_at, locked_by, attendance_on: bool,
         rows: [SheetRow], totals: { earned, bonus, deductions, paid, to_pay } }
GET  sheet/?month=YYYY-MM&format=csv  → text/csv
     columns: Staff, Job, Pay type, Rate, Days, Half days, Hours, Earned, Bonus, Cut, Paid, To pay

SheetRow {
  staff: PayrollStaff,
  pay: { pay_type, amount, effective_from } | null,      # the rate on the month's last day
  rate_changed_in_month: bool,
  basis: { days: "26", half_days: "2", hours: "182.50" },  # strings; monthly: days with a rate
  needs_attendance: bool,
  earned, bonus, deductions, paid, to_pay: "0.00" strings (to_pay whole units, e.g. "11000.00"),
  adjustments: [{ id, kind, amount, note, created_at }],
  payments: [{ id, number, date: "YYYY-MM-DD", amount, method, note, is_advance }]
}
  # rows: every active non-owner staff member, plus anyone with a payment / adjustment / rate
  # that month; no rate and nothing paid → pay null, earned 0 (UI says "Set pay").

POST adjustments/ { staff_id, month: "YYYY-MM", kind, amount, note }  → 201
DELETE adjustments/<id>/ → 204
     locked month → 409 month_locked. audit payroll.adjustment.add / .delete

POST pay/ { staff_id, month: "YYYY-MM", amount, method: "cash"|"upi",
            kind: "advance"|"salary", note?, client_uuid? }
     → 201 { expense: <expenses.md Expense>, voucher_print: <expenses.md VoucherPrint>,
             row: SheetRow }
     Creates the salary Expense on the request branch (X-Branch-Id / default), note
     "Advance" / "Advance · <note>" for kind advance (`is_advance` = note starts with
     "Advance"). Errors as Expenses create (400 amount / method; staff owner / not found).
     Allowed on a locked month (paying the balance after locking is normal).
     Audit: the Expenses `expense.create` row (no extra payroll row).

POST months/<YYYY-MM>/lock/     → 200 sheet;  already locked → 409 month_locked
POST months/<YYYY-MM>/unlock/ { reason (3..200) } → 200 sheet; not locked → 409 month_not_locked
     audit payroll.month.lock { month, totals } / payroll.month.unlock { month, reason }

GET  payslip/?staff_id=&month=YYYY-MM
     → { shop_name, address, month_label, currency_code, staff: PayrollStaff,
         pay, basis, earned, bonus, deductions, paid, to_pay, locked,
         adjustments, payments, printed_at }
```

Routes go in `core/module_gates.py` ROUTE_MODULES under `hr.payroll`; every audit action gets
a plain-words entry in `apps/audit/describe.py`.

## Web

Admin › **Payroll** (`/admin/payroll`), nav under Team when `hr.payroll` is on and the user is the
owner. Tabs **Salary sheet** | **Pay setup**.

- Salary sheet: month picker (‹ Nov 2026 ›), Lock month / Unlock (reason), CSV. Table: Staff
  (name, job, "No login" pill), Pay (₹15,000 / month · ₹600 / day · ₹80 / hour or "Set pay"
  link), Days / Hours, Earned, Bonus / Cut, Paid, **To pay**, actions **Pay**, **+ Bonus / cut**,
  **Payslip**. Totals row. A row shows "Needs attendance" for daily / hourly without it.
- Pay dialog: amount (defaults to To pay when > 0), Cash / UPI, Advance / Salary, note → after
  save the same voucher result as Expenses (prints on the bill printer with print app 1.2.8 and
  the switch on, else browser voucher print).
- Bonus / cut dialog: Bonus | Cut, amount, reason; listed under the row with a remove ✕ (not
  on a locked month).
- Payslip: browser print, 80 mm or A4 (like Reports › Print), shop name, staff, month, pay, basis,
  earned, bonus / cut lines, payments, To pay / Paid ahead.
- Pay setup: one row per staff member: Monthly / Daily / Hourly, amount, From date (default 1st of
  this month), Save; older rates listed under it (remove ✕).
- Expenses › Salary sheet shows "Pay amounts are set in Payroll" with a link when `hr.payroll` is on.

## As built (2026-11-15) — differences from the plan above

1. Not owner → 403 **`role_forbidden`** (the shop-wide code), not `forbidden`.
2. `POST pay/` → `{ expense, voucher_print, voucher, row }` (`voucher` = the Expenses slip payload
   for browser print). A repeated `client_uuid` → 200 with `meta.replayed=true`, `voucher_print: null`.
3. Payslip adds `month` ("YYYY-MM"), `needs_attendance`, and `printed_at` as shop-local text
   ("dd-mm-YYYY HH:MM").
4. Legacy Expenses `StaffSalary` counts only when the person has **no** PayRate at all (else a rate
   from the 15th would be filled for days 1–14 by its own mirror).
5. Mirror: current rate monthly → `StaffSalary` = amount; daily / hourly / only a future rate →
   the `StaffSalary` row is removed. Deleting a rate re-mirrors.
6. Hidden Salary expense type → pay answers 409 `salary_type_hidden`.
7. A salary note that itself starts with "Advance" is saved as "Salary · …".
8. Pay keeps the Expenses month range (12 back, 1 ahead); sheet / adjustments / payslip ±24.
9. CSV ends with a Total row; name / job cells are formula-safe.
10. Also: no-login people can't give manager-PIN approvals, are skipped by superadmin "preview as",
    and aren't counted as "staff logins" in the module turn-off popup; a non-Latin name makes the
    sign-in name `staff`, `staff-2`, …
11. Web: DELETE 204 handled as success; Pay dialog starts on Salary when To pay > 0, else Advance;
    the sheet's row buttons stay on one line (table scrolls inside its box on narrow desktops);
    phones (≤ 720 px) show one card per person.
