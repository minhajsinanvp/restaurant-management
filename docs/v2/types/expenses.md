# Expenses book (expense + salary vouchers)

_Asked by Mazak 2026-11-15 (handwritten list: expense vouchers, salary vouchers, purchase list
chicken / beef / rice / vegetables / oil / firewood / gas). Design approved 2026-11-15 ("Expenses
book OK"). Backend contract 2026-11-15; screens are built from this file._

App: `backend/apps/expenses` · Base: `/api/v1/expenses/` · Ops: `/api/v1/ops/tenants/<id>/expenses/`.

What the shop gets: a book of money paid out (chicken, gas, salary …) with a voucher number,
cash or UPI, an optional "paid to" (supplier / payee), a note, and a salary voucher per staff
member. Cash expenses lower the expected cash in Day close by themselves. Owner / manager get a
report (by type, by paid-to, by method, Sales − Expenses = Left, CSV); the owner gets a monthly
salary sheet. A wrong entry is never deleted: it is **cancelled with a reason** (struck through,
audited, out of every total, cash back in Day close).

## Module switch

| Key | Label | Area | Needs | Core | In presets |
|---|---|---|---|---|---|
| `expenses.book` | Expenses | `business` | `billing.pos` | no | **Everything** only |

- Off for every existing shop: no migration turns it on (a shop has the switch only when its plan
  has an enabled `PlanFeature` row for it). Superadmin turns it on per shop (Modules tab).
- Basic / Counter shop / Restaurant presets do not include it; Everything = all 21 switches.
- Off → every `/expenses/*` route answers `403 feature_disabled` (`details.module =
  "expenses.book"`); the ops switch stays open. The day report leaves its `expenses` block out
  while it is off. X / Z reports always carry the expenses keys (zeros when none): entries already
  linked to a till keep lowering its expected cash, since that money did leave the drawer.
- Data is kept when the switch goes off. Switch-off popup count: "N expense entries".

## Who may do what (`apps/core/roles.py`)

| Capability | owner | manager | cashier | waiter | kitchen | staff |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| `expenses.write` (book, list, cancel own) | ✓ | ✓ | ✓ | ✓* | | |
| `expenses.manage` (types, everyone's entries, report, CSV) | ✓ | ✓ | | | | |
| `expenses.salary` (salary entries, salary sheet, salary in totals) | ✓ | | | | | |

\* waiter only while `Tenant.waiters_can_bill` is on ("any role with billing rights"); otherwise
`403 role_forbidden`.

**Salary is owner only** (approved preview: "Only the owner writes salary", same as the salary
plan of 2026-11-01). Everyone without `expenses.salary` never sees a salary entry: not in lists,
details (404), totals, the report, paid-to suggestions or the salary type. To let managers do
salary, add `R.MANAGER` to `Cap.EXPENSES_SALARY` in `ROLE_MATRIX` (one line).

**Cashier window:** a role without `expenses.manage` sees entries of **today and yesterday** (shop
calendar dates of `created_at`) on the **request branch** only; `from` / `to` are clamped to that
(`meta.clamped: true`). They may cancel **their own** non-salary entries inside that window, and,
when the entry is in a till session, only while that till is still open.

Owner / manager: every entry of the shop (manager: non-salary), any branch, any dates (≤ 93 days per
request), cancel any entry they can see, at any time.

## Models

```
ExpenseType {                          # one list per shop
  id: UUID
  name: string                         # 1–40, unique per shop (case-insensitive)
  name_ml: string                      # 0–40, Malayalam (or any second language) name; kept + seeded, NOT shown on web since 2026-11-15 (waits for the Malayalam version module)
  is_salary: bool                      # exactly one per shop, seeded, not settable by the API
  is_active: bool
  sort_order: int                      # 0–9999, list order then name
}

Expense {
  id: UUID
  number: string                       # "V-0001" per shop (core.RunningNumber key "V"), never reused
  branch: Branch                       # request branch (X-Branch-Id, else default)
  expense_type: ExpenseType            # + snapshots type_name / type_name_ml / is_salary
  amount: Decimal(12,2)                # > 0, ≤ 1,000,000.00
  currency_code: string                # the shop's currency_code at save time
  method: "cash" | "upi"
  paid_to: string                      # 0–80, free text (supplier / payee)
  note: string                         # 0–200
  staff: User | null                   # salary only, required there (any role except owner)
  salary_month: date | null            # salary only: first day of the month it pays for
  status: "active" | "cancelled"
  cash_session: CashSession | null     # the open till of the branch when a CASH entry was saved
  created_by, created_at
  cancelled_by, cancelled_at, cancel_reason (3–200)
  client_uuid: UUID | null             # idempotent create, unique per shop
}

StaffSalary { user (one per shop), monthly_amount: Decimal(12,2) ≥ 0, currency_code, updated_by }
ExpenseSettings { one per shop: voucher_print: bool (default false), types_seeded: bool }
```

**Default types** (seeded once per shop, the first time the module is used: settings, types list or
a create; owner may rename / hide them afterwards, a hidden type is never re-seeded):

| sort | name | name_ml | is_salary |
|---|---|---|---|
| 10 | Chicken | ചിക്കൻ | |
| 20 | Beef | ബീഫ് | |
| 30 | Rice | അരി | |
| 40 | Vegetables | പച്ചക്കറി | |
| 50 | Oil | ഓയിൽ | |
| 60 | Firewood | വിറക് | |
| 70 | Gas | ഗ്യാസ് | |
| 80 | Salary | ശമ്പളം | yes |

## Objects in responses

Money is a string with 2 decimals; clients format it with `currency_code` (never a hardcoded ₹).
Dates `YYYY-MM-DD`, months `YYYY-MM`, times ISO 8601 UTC plus a `_local` text in shop time.

```jsonc
// ExpenseType
{ "id": "uuid", "name": "Chicken", "name_ml": "ചിക്കൻ", "is_salary": false, "is_active": true, "sort_order": 10 }

// Expense
{
  "id": "uuid",
  "number": "V-0007",
  "branch": { "id": "uuid", "code": "main", "name": "Main" },
  "type": { "id": "uuid", "name": "Chicken", "name_ml": "ചിക്കൻ", "is_salary": false },
  "amount": "1200.00",
  "currency_code": "INR",
  "method": "cash",                       // cash | upi
  "paid_to": "Rahim Chicken Centre",      // "" when not given
  "note": "",
  "staff": null,                          // salary: { "id": "uuid", "name": "Raju" }
  "salary_month": null,                   // salary: "2026-11"
  "status": "active",                     // active | cancelled
  "created_at": "2026-11-16T05:50:00Z",
  "created_at_local": "16-11-2026 11:20",
  "date": "2026-11-16",                   // shop calendar date of created_at
  "created_by": { "id": "uuid", "name": "Cashier" },
  "cancelled_at": null,
  "cancelled_at_local": "",
  "cancelled_by": null,                   // { id, name }
  "cancel_reason": "",
  "till": null,                           // cash + linked: { "session_id": "uuid", "status": "open" | "closed", "business_date": "2026-11-16" }
  "can_cancel": true,                     // for the caller (rules above)
  "client_uuid": null
}

// VoucherPrint (create / print answers)
{ "status": "queued" | "browser" | "off",
  "reason": null | "printers_off" | "no_bill_printer" | "print_app_too_old",
  "job_id": "uuid" | null,
  "min_print_app": "1.2.8" }

// Voucher (browser print + print job payload, see § Voucher slip)
```

## Endpoints

All under `/api/v1/expenses/`, all need `expenses.book` on (403 `feature_disabled`) and shop
membership. Errors use the usual envelope `{ ok:false, error:{ code, message, details } }`.

| Method | Path | Cap | URL name |
|---|---|---|---|
| GET | `settings/` | write | `expenses-settings` |
| GET, POST | `types/` | GET write · POST manage | `expenses-types` |
| PATCH | `types/<uuid>/` | manage (+ salary for the salary type) | `expenses-type-detail` |
| GET, POST | `` (the base) | write | `expenses` |
| GET | `<uuid>/` | write | `expense-detail` |
| POST | `<uuid>/cancel/` | write | `expense-cancel` |
| GET | `<uuid>/voucher/` | write | `expense-voucher` |
| POST | `<uuid>/print/` | write | `expense-print` |
| GET | `paid-to/` | write | `expenses-paid-to` |
| GET | `report/` | manage | `expenses-report` |
| GET | `salary-sheet/` | salary | `expenses-salary-sheet` |
| PUT | `salary-sheet/<user uuid>/` | salary | `expenses-salary-detail` |

### `GET settings/`

What the screen needs once on open (also seeds the default types).

```json
{
  "voucher_print": false,
  "currency_code": "INR",
  "timezone": "Asia/Kolkata",
  "today": "2026-11-16",
  "max_amount": "1000000.00",
  "methods": ["cash", "upi"],
  "cashier_days": 2,
  "day_close": { "on": true, "till_open": true, "session_id": "uuid" },
  "permissions": { "write": true, "manage": true, "salary": true },
  "branch": { "id": "uuid", "code": "main", "name": "Main" }
}
```

`day_close.on` = the Day close switch; `till_open` / `session_id` for the request branch.

### `GET types/?include_inactive=1`

`data: ExpenseType[]` ordered by `sort_order`, `name`. Active only unless `include_inactive=1`
(manage only; ignored for others). The salary type only for `expenses.salary`.

### `POST types/` (manage)

Body `{ "name": "Pepsi crates", "name_ml"?: "", "sort_order"?: 90 }` → 201 ExpenseType.
`sort_order` default = last + 10. Audit `expense_type.create`.

- 400 `validation_error` (`details.name`): blank / > 40 chars; `name_ml` > 40.
- 409 `type_exists`: another type (active or hidden) has the same name (case-insensitive).

### `PATCH types/<id>/` (manage)

Body any of `{ name, name_ml, is_active, sort_order }` → 200 ExpenseType. `is_salary` is ignored.
Audit `expense_type.update` `{before, after, changed}` (no row when nothing changed).
The salary type: 404 for a caller without `expenses.salary`. Old entries keep their type-name
snapshot after a rename. 404 for another shop's type.

### `GET ` — list

Query: `from`, `to` (shop dates; none = today, `from` alone = from that day to today, `to`
alone = that one day; ≤ 93 days), `branch` (id or code or `all`;
manage only, default `all`; others always the request branch), `type` (type id), `method`
(`cash|upi`), `status` (`active` | `cancelled` | `all`, default `all`), `mine=1`, `staff`
(user id; salary), `q` (number / paid-to / note contains), `limit`/`offset` (opt-in, max 200;
without them the newest 500 rows and `meta.pagination`).

Newest first. `data: Expense[]`.

```json
"meta": {
  "date_from": "2026-11-16", "date_to": "2026-11-16", "clamped": false,
  "currency_code": "INR",
  "totals": { "count": 12, "total": "8450.00", "by_method": { "cash": "6450.00", "upi": "2000.00" },
              "cancelled_count": 1, "cancelled_total": "300.00", "includes_salary": false },
  "pagination": { "limit": 500, "offset": 0, "count": 13, "next_offset": null }
}
```

`totals` cover every row of the filter (not only the page; `status` does not change them) and
leave cancelled rows out except in `cancelled_*`; salary rows only for `expenses.salary`
(`includes_salary`).

### `POST ` — book an expense

Header `Idempotency-Key` optional (outbox replay); body:

```json
{
  "expense_type_id": "uuid",
  "amount": "1200.00",
  "method": "cash",
  "paid_to": "Rahim Chicken Centre",
  "note": "",
  "staff_id": null,
  "salary_month": "2026-11",
  "client_uuid": "uuid"
}
```

- `staff_id` required for the salary type, refused for other types; `salary_month` (`YYYY-MM`)
  only for salary, default the current shop month, at most 12 months back / 1 ahead.
- Inside one transaction: next number `V-NNNN`; for **cash**, with Day close on and a till open on
  the branch, the entry is linked to that till (`till` in the answer). Audit `expense.create`.
- Same `client_uuid` again (same shop) → **200** with the first entry (no second voucher, no
  second print, `voucher_print: null`, `meta.replayed: true`). An `Idempotency-Key` replay
  returns the stored 201 answer as usual (offline.md).
- When the voucher switch is on, a voucher slip is queued (§ Voucher slip).

201:

```json
{ "expense": Expense, "voucher_print": VoucherPrint, "voucher": Voucher }
```

`voucher` is always there: when `voucher_print.status == "browser"`, the web prints it in the
browser (the switch is on but no print app can print it); `"off"` = print nothing automatically.

Errors (400 `validation_error` with `details.<field>` unless named):

| When | Code / field |
|---|---|
| unknown / hidden / other shop's type | `expense_type_id` |
| salary type without `expenses.salary` | 403 `salary_forbidden` |
| amount ≤ 0, > 1,000,000.00, more than 2 decimals, not a number | `amount` |
| method not cash / upi | `method` |
| paid_to > 80, note > 200 | `paid_to` / `note` |
| salary without staff / staff not in this shop / staff is the owner / staff on a non-salary type | `staff_id` |
| bad `salary_month` | `salary_month` |
| waiter while waiters can't bill, kitchen, staff | 403 `role_forbidden` |

### `GET <id>/`

200 Expense. 404 `not_found` for another shop's entry, a salary entry without `expenses.salary`,
and (cashier window) an entry outside today / yesterday or another branch.

### `POST <id>/cancel/`

Body `{ "reason": "Wrong amount" }` (3–200 chars) → 200 Expense (`status: "cancelled"`).
Audit `expense.cancel` `{number, amount, method, type, reason, is_salary, till_status}`.

- 400 `validation_error` `details.reason`.
- 409 `already_cancelled`.
- 403 `cancel_forbidden`: a cashier on someone else's entry, or the entry's till is already closed
  (message says "Ask the owner or manager").
- A cancel never changes a Z report already printed (immutable). Cancelling a cash entry of a
  **closed** till (owner / manager only) only takes it out of the expenses report and lists.

### `GET <id>/voucher/`

200 Voucher (below), for browser printing or a reprint on screen. Works whatever the switch.
A cancelled entry's voucher says CANCELLED.

### `POST <id>/print/`

Queue the voucher slip again on the bill printer (`is_copy: true`, prints "COPY").
→ 200 `{ "voucher_print": VoucherPrint, "voucher": Voucher }`. Same gates as on create, except
that the shop switch is not needed (staff asked for it); `status: "browser"` when no print app can
print it.

### `GET paid-to/?q=&type=`

Up to 20 earlier payee names of this shop (every branch and date, cancelled entries too; salary
entries only for `expenses.salary`), most used first: `data: [{ "name": "Rahim Chicken Centre", "count": 14, "last_used_at": "…" }]`.
`q` = contains (case-insensitive), `type` = only entries of that type. Same name with other
capitals is one row (the newest spelling).

### `GET report/` (manage) — and CSV

Query: `from`, `to` (same rules as the list, ≤ 93 days), `branch` (id / code / `all`, default
`all`), `format=csv` (any `Accept` header works for the CSV).

```json
{
  "date_from": "2026-11-01", "date_to": "2026-11-30", "timezone": "Asia/Kolkata",
  "currency_code": "INR", "branch": null, "branch_scope": "all",
  "includes_salary": true,
  "count": 41, "total": "48250.00",
  "by_method": { "cash": "40250.00", "upi": "8000.00" },
  "cancelled_count": 2, "cancelled_total": "650.00",
  "by_type": [ { "type_id": "uuid", "name": "Salary", "name_ml": "ശമ്പളം", "is_salary": true, "count": 4, "total": "21000.00" } ],
  "by_paid_to": [ { "paid_to": "Rahim Chicken Centre", "count": 9, "total": "10800.00" },
                  { "paid_to": "", "count": 20, "total": "30100.00" } ],
  "by_day": [ { "date": "2026-11-01", "count": 3, "total": "2100.00" } ],
  "sales": { "net_sales_total": "182400.00", "sales_total": "183000.00",
             "credit_notes_total": "600.00", "closed_invoices": 812 },
  "left": "134150.00"
}
```

- Active entries only, except `cancelled_*`. `by_type` and `by_paid_to` most money first
  (`paid_to: ""` = not given, last). `by_day` every day of the range, 0 rows included.
- `sales.net_sales_total` is the **same figure as Reports** (`GET /reporting/day/`
  `net_sales_total` for the same dates and branch: closed bills − credit notes).
  `left = net_sales_total − total`.
- Manager (no `expenses.salary`): salary left out everywhere, `includes_salary: false`.
- `format=csv` → `text/csv` attachment `expenses-<from>-to-<to>.csv` (UTF-8 BOM, formula-safe
  cells), one row per entry (cancelled too), columns: Date, Time, Voucher, Type, Type (second
  name), Amount, Currency, Paid by, Paid to, Staff, Salary month, Note, Branch, Entered by, Status,
  Cancelled by, Cancel reason.

### `GET salary-sheet/?month=YYYY-MM` (salary)

```json
{
  "month": "2026-11", "currency_code": "INR",
  "rows": [
    { "staff": { "id": "uuid", "name": "Raju", "role": "staff", "is_active": true },
      "monthly_amount": "12000.00", "paid": "5000.00", "payments": 2,
      "balance": "7000.00", "last_paid_at": "2026-11-10T06:00:00Z" },
    { "staff": { "id": "uuid", "name": "Anil", "role": "cashier", "is_active": false },
      "monthly_amount": null, "paid": "3000.00", "payments": 1, "balance": null, "last_paid_at": "…" }
  ],
  "totals": { "monthly": "12000.00", "paid": "8000.00", "balance": "7000.00" }
}
```

- Rows: every active staff member except owners, plus anyone (inactive too) with a salary payment
  in that month; ordered by name.
- `paid` = Σ active salary entries with that `salary_month` (advances included);
  `balance = monthly − paid` (negative = paid more), `null` when no amount is set.
  `totals.balance` sums only rows with an amount.
- Default month = current shop month. Bad month → 400 `validation_error` `details.month`.

### `PUT salary-sheet/<user_id>/` (salary)

Body `{ "monthly_amount": "12000.00" }` (`null` clears it) → 200 the row as in the sheet (current
month). Audit `staff.salary_set` `{staff_id, before, after}` (no row when unchanged).
404 for a user of another shop; 400 `details.staff_id` for an owner, `details.monthly_amount` for
a bad amount (< 0, > 1,000,000.00).

## Day close effect

Cash expenses are their **own line** in the till, next to pay-outs (they are not CashMovements):

```
expected_cash = opening_float + cash sales + cash tips + pay-ins − pay-outs − cash refunds − cash expenses
```

- **Cash expenses** = Σ amount of **active** cash expenses linked to this till session
  (`Expense.cash_session`). The link is set when the entry is saved: cash, Day close on, a till
  open on that branch (the till row is locked, so a close and a save never cross). UPI never
  touches the drawer.
- A cancel takes the entry out at once (the X report and the next close see the cash back).
- Saved with no till open (or Day close off): no link, the till is never touched. The answer shows
  `till: null`; the screen may warn "Not in Day close: no till is open".
- A till close (`close_session`) computes expected with the same formula, so variance stays right.
- With `expenses.book` off the line still counts entries already linked (the money did leave the
  drawer); new entries can't be made.

X / Z body (day-close.md) gets:

```
cash { …, expenses_cash, expected_cash }            # expenses_cash = "0.00" when none
expenses { cash: {amount, count}, upi: {amount, count}, total, count }   # active only
expense_rows [ { number, type, method, amount, paid_to, by, at } ]       # active, oldest first
```

`expenses.cash` = the linked cash entries; `expenses.upi` = UPI entries of the branch saved inside
the session window `[opened_at, period_end]`. A salary row shows type "Salary" without the staff
name. Old Z snapshots have none of these keys (reprint as issued).

**Z slip on paper (print job payload only, the snapshot is unchanged):** print apps up to 1.2.7
know nothing of expenses, so the server folds them into the pay-out lines they already print:
`cash.pay_outs` = pay-outs + cash expenses, and one `cash_movements` row per cash expense
`{kind: "pay_out", amount, reason: "Expense V-0007 Chicken"}`; `cash.pay_outs_include_expenses:
true` marks it. The paper adds up on every print app version.

## Day report

`GET /reporting/day/` adds, only while `expenses.book` is on:

```json
"expenses": { "count": 12, "total": "8450.00", "by_method": { "cash": "6450.00", "upi": "2000.00" },
              "includes_salary": true }
```

Same dates / branch as the report; salary only for `expenses.salary`.

## Voucher slip

**Shop switch** `expense_voucher_print` (`ExpenseSettings.voucher_print`, default **off**), changed
only by superadmin:

- `GET /api/v1/ops/tenants/<id>/expenses/` → `{ "expense_voucher_print": false }`
- `PATCH` same path `{ "expense_voucher_print": true }` → same shape. Not a boolean / missing →
  400 `validation_error` `details.expense_voucher_print`. Platform shop → 400, unknown → 404.
  Audit `tenant.settings.update` `{before, after, changed: ["expense_voucher_print"]}` (no row
  when unchanged). Open for every module state.

**Path chosen: new print job kind `expense_voucher` + browser fallback.** Print app 1.2.5 / 1.2.7
has no generic "pre-laid-out text" kind: every builder (bill, kot, kot_move, credit_note,
z_report, drawer_kick) draws its own fixed layout. A print app only claims the kinds it lists
in `kinds=` (1.2.5 / 1.2.7: bill, kot, kot_move, credit_note, z_report[, drawer_kick]), so a new
kind sent to them would sit unclaimed and time out as a failed job (and a build that did take it
prints "Unknown job kind … Update MeelMate Print"). Faking a voucher as a bill would print a BILL
heading and totals (wrong document). So:

1. Kind `expense_voucher` (print-jobs.md § EXPENSE_VOUCHER payload), routed like a bill (the
   branch's Bills station), one copy, never in `LEGACY_AGENT_KINDS`: only claimed by a print app
   that lists `expense_voucher` in `kinds=`.
2. **Version gate** `EXPENSE_VOUCHER_AGENT_VERSION = 1.2.8`: a job is created only when at least
   one print app that would take the branch's bills reports `agent_version ≥ 1.2.8`. Else no job
   (`status: "browser"`, `reason: "print_app_too_old"`) and the web prints `voucher` in the
   browser. Mazak on 1.2.5 / 1.2.7: browser print until the print app is updated.
3. Other gates in order: switch off → `off`; Printers module off → `browser/printers_off`;
   no print app for the branch's bills (managed routing with no Bills printer, or no print app at
   all) → `browser/no_bill_printer`; then the version gate.

**Voucher** (= the job payload, and `GET <id>/voucher/`):

```json
{
  "doc": "expense_voucher",
  "title": "EXPENSE VOUCHER",              // SALARY VOUCHER for the salary type
  "shop_name": "Mazak Arabic Restaurant",
  "address": "Kalankavu",                  // branch address, else the shop's city / address line
  "branch_name": "Main",
  "number": "V-0007",
  "date_local": "16-11-2026 11:20",
  "type": "CHICKEN",                       // upper-case English name (ESC/POS has no Malayalam)
  "type_ml": "ചിക്കൻ",                     // browser print only
  "staff_name": "",                        // salary
  "salary_month": "",                      // "Nov 2026" for salary
  "paid_to": "Rahim Chicken Centre",
  "note": "",
  "method": "CASH",
  "amount": "1200.00",
  "currency_code": "INR",
  "given_by": "Cashier",
  "cancelled": false,
  "cancel_reason": "",
  "is_copy": false,
  "rows": [ { "label": "Voucher", "value": "V-0007" }, { "label": "Date", "value": "16-11-2026 11:20" },
            { "label": "Type", "value": "CHICKEN" }, { "label": "Paid to", "value": "Rahim Chicken Centre" },
            { "label": "Paid by", "value": "CASH" } ],
  "footer": ["Given by: Cashier", "Received: ________________"]
}
```

Slip layout (approved preview): shop name (bold, centred), address, rule, title (bold, centred),
rule, `rows` as label-left / value-right, rule, **AMOUNT** right (bold, double height), rule,
`footer` lines (blank line before "Received"). `is_copy` → "COPY" under the title; `cancelled` →
"CANCELLED" + reason. Money printed with the shop currency (the print app's own money formatting,
as on bills).

**Print app 1.2.8 (built 2026-11-15, print-agent.md § Expense vouchers):** MeelMate Print 1.2.8 adds `build_expense_voucher(p)`
to `render.py` `BUILDERS` (layout above, 58 and 80 mm), and `"expense_voucher"` to
`config.job_kinds()`. No other change; the server gate opens by itself when a print app reports
1.2.8.

## Audit actions (all with plain rows in `apps/audit/describe.py`)

| Action | Tab | Sentence |
|---|---|---|
| `expense.create` | Cash day | "paid {m:1200.00} for Chicken to Rahim" / "paid salary {m:5000.00} to Raju"; note "V-0007 · CASH" |
| `expense.cancel` | Cash day | "cancelled expense V-0007 ({m:1200.00}, Chicken)"; note = reason |
| `expense_type.create` | Settings | "added expense type Pepsi crates" |
| `expense_type.update` | Settings | "changed expense type Chicken: name Chicken → Kozhi" / "hid expense type Gas" |
| `staff.salary_set` | Staff | "set Raju's monthly salary to {m:12000}" |
| `tenant.settings.update` | Settings | "turned on expense voucher printing" (superadmin) |

Payload keys: `expense.create` `{number, type, amount, method, paid_to, is_salary, staff_id,
salary_month, branch, in_till}`; `expense.cancel` `{number, type, amount, method, reason,
is_salary, staff_id, till_status}`; `staff.salary_set` `{staff_id, staff_name, before, after}`
(amounts as strings, `null` = not set). `GET /audit/logs/` leaves salary rows out
(`staff.salary_set`, and `expense.create` / `expense.cancel` with `is_salary`) for a viewer
without `expenses.salary`, so a manager never sees them in Admin › Audit log (rows and counts).
Superadmin Activity shows everything.

## Web (built 2026-11-15)

Shared code: `web/src/lib/expenses.ts` (types, calls, pure helpers), `components/expenses/`
(`ExpenseBook`, `VoucherSlip`, `ExpenseReportPanel`, `SalarySheetPanel`), `styles/expenses.css`.
Every right comes from `permissions` of `GET settings/`, never the role name.

- **Admin › Expenses** `/admin/expenses` (nav: Reports group; gate `expenses.book` in
  `ADMIN_ROUTE_FEATURES`). Tabs **Book** (always) · **Report** (`manage`) · **Salary sheet**
  (`salary`); one tab = no tab bar.
  - Book = approved preview layout: left card "New expense" (type chips, English name only — Malayalam hidden 2026-11-15 until the Malayalam version module,
    `+ Add type` for `manage` opens add / hide types; Salary chip only with `salary`, then
    **Staff name** (active staff from `GET salary-sheet/`, with their balance) and **For month**
    (12 back … 1 ahead); amount; Cash / UPI; Paid to with `GET paid-to/?type=` suggestions; note;
    **Save & print voucher** ("Save expense" while the shop's voucher switch is off)); under it
    **Today** (`from=to=today`), cancelled rows struck through with "Cancelled: reason", Print and
    Cancel… (reason sheet, 3–200 letters) per row, Cancel only when `can_cancel`. Right column:
    the voucher slip (follows the form as a preview, then shows the saved / printed voucher),
    "This month by type" bars + Sales / Expenses / Left and "By supplier this month" (`manage`,
    from `GET report/` this month), Rules.
  - Report: date presets as Reports (default This month), branch picker when Branches is on and
    there is more than one branch, totals (paid out, entries, cash, UPI, cancelled count / money),
    bars by type with Sales − Expenses = Left, by paid-to, **Download CSV** (`format=csv`).
  - Salary sheet: month ‹ › (12 back … 1 ahead), Staff / Monthly / Paid / Balance, monthly amount
    edited in the row (Enter saves, Esc cancels, empty = not set), totals row.
- **POS › Expenses** `/pos/expenses` (gate `billing.pos` + `expenses.book` in
  `featuresForPosPath`): the same Book without the month cards; today's list is the user's own
  (`mine=1`). Reached from the name menu ("Expenses", roles that may bill) and POS › Day
  ("Expenses…" next to Pay-in / pay-out). Saves go through the offline outbox
  (`mutateOrQueue`, kind `expense.create`, `Idempotency-Key` = `client_uuid`): offline, the
  entry waits on the device and is saved when back online (its voucher is then printed from the
  list). Admin saves are online only.
- **Voucher:** `voucher_print.status == "browser"` → the slip is drawn and `window.print()`
  runs (80 mm `@page`, only `.exp-print-root` prints, as the sales statement); `queued` → a note
  "Voucher sent to the bill printer."; `off` → nothing. Print on a row = `POST <id>/print/`, same
  rule (prints COPY). The browser slip shows the English type only (2026-11-15; `type_ml` still sent, not drawn).
- **Day close** (`DayReportView`, used by POS Day X / Z, Admin Day close): "- Expenses (cash)"
  under Pay-outs when `cash.expenses_cash` is present, and an **Expenses** block listing
  `expense_rows` (UPI rows marked UPI) with Cash (n), "UPI, not in drawer (n)" and the total.
  Older reports without the keys look as before.
- **Reports** (`/admin/reports`): an Expenses card (paid out, cash, UPI, Sales − Expenses = Left
  from `net_sales_total`) when the day report has `expenses`.
- **Superadmin → shop → Printers:** "Print expense vouchers" On / Off (Save vouchers), note that
  print app 1.2.8+ prints on the bill printer and older apps print from the browser.
- Plan module catalog comes from `GET /ops/modules/` (no web copy); the shop-side label is
  `MODULE_LABELS["expenses.book"] = "Expenses"`.
