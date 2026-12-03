# Reporting types — MeelMate ERP V2

Owner/manager sales summary. Read-only over Billing + Orders + Tables + Shifts.

Plan module: `reports.sales` (plan-modules.md, switch since 2026-10-29; the admin dashboard summary
stays open). Parts follow other modules: low stock and Profit per item → `inventory.stock`, shifts
panel → `staff.shifts`, branch selector → `tenant.branches`.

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

  voids_count: int             # void actions in range: audit rows of the Voids group (audit.md
                               #   § Voids group), by created_at — the rows Admin → Audit log shows
                               #   for those dates with Action "Voids" (2026-10-30; before: OrderLine
                               #   status=void by updated_at, which missed part removals 3 → 2)
  voids_qty: Decimal           # items taken off by those actions (§ Voids)

  shifts_started: int          # StaffShift clocked_in_at in range
  shifts_open_now: int         # open shifts *now* (scoped)
  shift_hours: Decimal         # closed shifts only; hours in range window

  # Module switches (plan-modules.md, 2026-10-29): shifts_* / shift_hours only while Shifts is
  # on, occupied_tables only while Tables is on, low_stock_* only while Stock is on (absent
  # otherwise).

  open_orders: int             # snapshot *now* (not historical)
  occupied_tables: int         # snapshot *now*
  low_stock_count: int         # snapshot *now* — qty <= reorder
  low_stock_sample: string[]   # up to 5 names

  top_items: Array<{           # up to 10 by qty from closed invoice lines
    name: string
    quantity: Decimal
    revenue: Decimal
  }>

  # 2026-10-24 ("better reports") — same branch scope as the rest; Decimals are strings in JSON
  avg_bill: Decimal            # sales_total / closed_invoices, 2 places half-up; "0.00" when none
  by_hour: Array<{             # 24 rows, clock hour of closed_at (shop tz), business-day order 5..23, 0..4 (business-day.md)
    hour: int, bills: int, sales: Decimal    # empty hour: 0, "0.00"
  }>
  # 2026-12-03 (phone Reports tab, owner-app.md § Reports) — additive, same branch scope
  by_item: Array<{             # one row per MENU ITEM (sizes / variants merged), most plates first,
    menu_item_id: UUID         #   then most money, then name; every ACTIVE item (0 sold included)
    name: string               #   plus items no longer on the menu that sold in range
    category_id: UUID | null   #   (is_active false); lines with no menu item are left out (they
    category_name: string      #   are in item_sales by name). At most 500 rows. Same queries as
    is_active: bool            #   slow_items (no extra query).
    quantity: Decimal
    revenue: Decimal
  }>
  slow_items: Array<{          # up to 10 ACTIVE menu items with the fewest sold in range (0 included),
    menu_item_id: UUID         #   fewest first, then name. Items are shop-wide (MenuItem.is_active);
    name: string               #   sold counts follow the branch scope, like top_items. name = the
    quantity: Decimal          #   item's current name; quantity Σ line quantity, revenue Σ
    revenue: Decimal           #   line_total (as top_items); never sold: "0.000" / "0.00"
  }>
  compare: {                   # the same number of days right before date_from (1 day → the day
    date_from: string,         #   before; 7 days → the 7 before), same branch scope
    date_to: string,
    closed_invoices: int, sales_total: Decimal, avg_bill: Decimal
  }

  # 2026-10-30 ("reports you can read": fact cards, money bars) — additive, same branch scope
  top_items_by_revenue: Array<{  # up to 10 closed-bill lines grouped like top_items (one row per
    name: string               #   printed name, so each size is its own row), most money first,
    quantity: Decimal          #   then most sold, then name
    revenue: Decimal
  }>
  items_sold: {                # every closed-bill line in range (not just the top 10): the base for
    quantity: Decimal          #   "share of plates" / "share of item sales" on the Reports cards
    revenue: Decimal           # Σ line_total, as top_items revenue
  }
  unsold_items_count: int      # ACTIVE menu items with 0 sold in range: the full count (slow_items
                               #   shows at most 10 of them)

  # 2026-11-15 ("print sales statement") — additive, same branch scope
  shop_name: string            # Tenant.name, for the printed statement header
  discount_total: Decimal      # Σ discount_amount + line_discount_amount of the closed bills in
                               #   range (bill discount + item adjustments incl. complimentary)
  item_sales: Array<{          # EVERY closed-bill line row grouped like top_items (one row per
    name: string               #   printed name, so each size is its own row), most money first,
    quantity: Decimal          #   then most sold, then name; at most 500 rows (no extra query:
    revenue: Decimal           #   the same grouped query as top_items)
  }>

  # 2026-11-15 (expenses.md § Day report) — only while `expenses.book` is on (key absent otherwise)
  expenses?: {
    count: int                 # active expense entries saved in range (created_at), same branch scope
    total: Decimal
    by_method: { cash: Decimal, upi: Decimal }
    includes_salary: bool      # salary entries only for a viewer with expenses.salary (owner)
  }

  # 2026-11-15 (phone Owner tabs, 7-day bars; owner-app.md) — additive, same branch scope
  by_day: Array<{              # one row per BUSINESS day date_from..date_to (business-day.md: a bill
    date: string,              #   at 00:30 counts on the day before), oldest first, empty days
    bills: int,                #   bills 0 / sales "0.00". Σ bills = closed_invoices, Σ sales =
    sales: Decimal             #   sales_total. One GROUP BY on the date of (closed_at − day_end_hour)
  }>                           #   in the shop tz. Also inside the dashboard window (Reports off).
}
```

`reporting.services.net_sales_for_range(tenant, start, end, branch)` returns the same
`sales_total` / `credit_notes_total` / `net_sales_total` / `closed_invoices` for any window; the
Expenses report's "Sales" uses it so both screens always show the same net sales.

A fixed number of queries whatever the bill or item count (by_hour is one `GROUP BY` on the
hour of `closed_at AT TIME ZONE <shop tz>`). `top_items` and `top_items_by_revenue` come from
one grouped query (sorted twice in Python; `top_items` ties now go by name); `items_sold` and
`unsold_items_count` come from the slow-items queries.

## Branch scope

| Query | Meaning |
|-------|---------|
| (omit) or `branch=all` | Entire tenant |
| `branch=<uuid>` | That branch id |
| `branch=<code>` | Active branch by code (e.g. `main`) |

Does **not** use `X-Branch-Id` for filter — report scope is explicit so Admin **Use** shop does not silently change numbers. Live floor snapshots (`open_orders`, `occupied_tables`, `shifts_open_now`, `low_stock_count`) use the same scope.

Invoices / payments / invoice lines filter on `Invoice.branch`. Voids on the `Order.branch` of each audit row's order. Shifts on `StaffShift.branch`. Low stock on `StockItem.branch`.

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
- Module switches (plan-modules.md § Server gating map): `/reporting/*` needs Reports
  (`reports.sales`); `item-profit/` also needs Stock; `staff/me/` follows POS billing (POS floor
  chip). With Reports off, `day/` still answers the admin dashboard window (today or the last 7
  days up to today, no branch filter); anything else → 403 `feature_disabled`.
- `GET /api/v1/reporting/item-profit/` — profit per item, same params and rights as `day/` (§ Item profit)
- `GET /api/v1/reporting/open-orders/` — the orders behind `open_orders`, `?branch=` only (§ Open orders list)
- `GET /api/v1/reporting/orders/` — every order of the period with its insights, filters + counts + summary (§ Orders history)

## Item profit (2026-10-24)

```
ItemProfitReport {
  date_from, date_to, timezone, currency_code, branch, branch_scope   # as DayReport
  items: Array<{               # one row per menu item + size sold in range, highest profit first
    menu_item_id: UUID
    variant_id: UUID | null
    name: string               # "Alfaham" ; size in variant_name
    variant_name: string       # "Quarter" | ""
    quantity: Decimal          # Σ line quantity, 3 places ("4.000")
    revenue: Decimal           # Σ line taxable value (after discounts, before GST)
    unit_cost: Decimal | null  # recipe × size share × stock cost_per_unit, TODAY's recipe and costs
    cost: Decimal | null       # unit_cost × quantity
    profit: Decimal | null     # revenue − cost
    margin_pct: Decimal | null # profit / revenue × 100, 1 decimal
    cost_status: "ok" | "no_recipe" | "missing_cost"
    missing_costs: string[]    # stock items in the recipe with no cost_per_unit
  }>
  totals: {
    revenue: Decimal           # every row
    costed_revenue: Decimal    # rows with cost_status "ok"
    cost: Decimal, profit: Decimal, margin_pct: Decimal | null   # over the "ok" rows
  }
}
```
- Closed bills in range (`closed_at`), same branch scope rules (`?branch=`, `Invoice.branch`).
  Every bill line has a menu item (direct `POST lines/` ones too), so every line counts; open
  and void bills never. Modifiers / add-ons are not costed (no recipe for them yet). Credit notes
  (returns) are not netted off here (the day report's `net_sales_total` does that).
- `revenue` = Σ `InvoiceLine.taxable_value`: after the item adjustment and the line's share of
  the bill discount; it also holds the line's share of the service charge and its parcel
  packing charge (packing-charge.md). Never GST (inclusive-price bills too).
- `name` / `variant_name` are the item's and size's **current** names; a removed item or size
  still has its rows.
- Money is 2 places half-up, `margin_pct` 1 place half-up; JSON strings, `null` when not
  costed (and `margin_pct` null when revenue is 0). `unit_cost` is rounded first, then
  `cost = unit_cost × quantity` (rounded), so the shown numbers multiply out.
- `cost_status`: `"no_recipe"` = the item has no recipe component; `"missing_cost"` = a
  component's stock item has no `cost_per_unit` (`missing_costs` = their names, A–Z); else
  `"ok"`. A cost of 0 counts as set.
- Order: `"ok"` rows by `profit` (highest first), then the other rows by `revenue` (highest
  first); ties by name, size name.
- Rights: as `day/` (owner / manager, `Cap.REPORTING_READ`; others 403 `role_forbidden`).
  Bad `date` / `from` / `to` / `branch` → 400 `validation_error`, as `day/`.
- **Size share**: `MenuItemVariant.recipe_share: Decimal` (0.001–99.999, default **1**, `db_default`
  1) — the part of the item's recipe one unit of that size uses (Quarter 0.25, Half 0.5, Full 1).
  Catalog variant read / write carry it (catalog.md); Admin → Menu → item → sizes: **Recipe share**.
  Stock deduction at close uses it too (inventory.md § RecipeComponent): `qty_per_sale × share ×
  quantity`. Default 1 = the deduction is unchanged until a shop sets shares.
- A fixed number of queries whatever the item count: 2 (the grouped bill lines with item / size
  names and shares joined in, and the recipe components of the items sold).
  Code: `apps/reporting/item_profit.py`.

## Voids (2026-10-30)

One void = one audit row of the Voids group (audit.md § Voids group), so the dashboard tile, the
Reports Voids panel and Admin → Audit log (Action "Voids", same dates) always show the same count.
Quantity per row:

| Action | Items taken off |
|---|---|
| `order.line.void` | `quantity` |
| `order.cancel` | Σ `lines[].quantity` |
| `order.line.quantity_decrease` | `voided_quantity` (a fired line cut, e.g. 3 → 2 = 1) |
| `invoice.remove_items` | Σ `lines[].quantity_removed` (whole lines and part removals) |

With `branch=` a row counts when its order (`object_id` of `order.cancel`, else
`payload.order_id`) is in that branch. Two queries whatever the number of voids. Day close keeps
its own "Voided lines" count (cash-desk, lines with status void).

## Open orders list (2026-10-30)

`GET /api/v1/reporting/open-orders/?branch=` — the orders counted by the day report's
`open_orders` (active, at least one item, same branch scope), oldest first, at most 200. Opened
from the Admin dashboard **Open orders** tile (`/admin/open-orders`), read-only.

- Rights: `Cap.REPORTING_READ` (owner / manager). Module: POS billing (`billing.pos`); off → 403
  `feature_disabled`. `branch` as § Branch scope; bad value → 400 `validation_error`.
- `meta: { count (all matching orders), limit: 200 }`.

```
OpenOrderRow {
  id: UUID
  number: string
  status: "open" | "in_kitchen" | "ready" | "served"
  table_label: string           # "" when no table
  token_label: string           # "Token 23" for a takeaway with a token, else ""
  is_parcel: bool
  taken_by: StaffRef | null     # staff-sales.md
  created_at: datetime
  items: Array<{ name: string, quantity: Decimal, status: string }>   # non-void lines
  amount_due: Decimal           # still to collect: unbilled lines' bill total + open bills' due
                                #   (GET /orders/totals/ unbilled_total + bill_due)
  bill_printed: bool            # an open bill of this order was printed for the guest
  currency_code: string
}
```

A fixed number of queries whatever the number of orders.

## Orders history (2026-10-31)

`GET /api/v1/reporting/orders/` — every order taken in the period as cards with what happened
to it (owner: "all orders happened in shop like order card ... default today ... cards showing
useful insight"). Opened from Admin → **Orders** → **All orders** (`/admin/orders`), read-only.

- Rights / module / `branch` as § Open orders list (`Cap.REPORTING_READ`, `billing.pos`).
- Period: `date` / `from` / `to` as `day/` (business days ending at the shop's `day_end_hour`,
  business-day.md; none = today). An
  order belongs to the period by its `created_at`, so a bill paid after midnight stays on the
  day the order was taken (Reports count bills by `closed_at`: totals can differ at the edges).
- Left out: `merged` orders (their items live on the order they joined) and orders that never
  had a line (a table opened, nothing added). Void lines count as lines, so a cancelled order
  and an order whose only item was voided are listed.
- Filters (any mix; bad value → 400 `validation_error`):
  - `state` = `open` | `unpaid` | `paid` | `cancelled` (blank = all)
  - `kind` = `table` (on a floor table: `table` set) | `token` (`token_label` set: a token
    and no table) | `parcel` (`is_parcel`)
  - `taken_by` = `<staff uuid>` | `me` | `none` (staff-sales.md)
- `limit` (default 60, max 200: more → 200, 0 → 60) / `offset`; not a whole number or below
  0 → 400 `validation_error`. Newest first (`created_at`, then `id`).

State (one per order):

| state | rule |
| --- | --- |
| `cancelled` | order status `cancelled` |
| `paid` | order status `billed` (every line on a closed bill) |
| `unpaid` | still active, and one of its bills is open: its own `invoice` or a bill one of its lines is on (printed / pay later, money due) |
| `open` | still active, no open bill (on the floor, not billed yet) |

```
OrderHistoryRow {
  id: UUID
  number: string
  state: "open" | "unpaid" | "paid" | "cancelled"
  status: string                # the order's own status (open / in_kitchen / ready / served / billed / cancelled)
  table_label: string           # "" when none
  token_label: string           # "Token 23", else ""
  is_parcel: bool
  is_quick_bill: bool
  taken_by: StaffRef | null
  created_at: datetime
  paid_at: datetime | null      # paid: the latest closed_at of its closed bills
  bill_printed_at: datetime | null  # unpaid: its open bill's pre_bill_printed_at (the bill's
                                #   LATEST pre-bill: a reprint moves it; no first-print time is
                                #   stored), else that bill's created_at; several open bills →
                                #   the earliest. open / paid / cancelled: null
  items: Array<{ name: string, quantity: Decimal, modifiers: string[] }>
                                # non-void lines, oldest first, at most 6 (cancelled: every line)
  items_more: int               # lines past those 6
  quantity: Decimal             # Σ quantity of the lines counted in items (+ items_more), "5.000"
  total: Decimal                # paid / unpaid / open: Σ total of its non-void bills; open /
                                #   unpaid add the bill preview of its unbilled non-void lines
                                #   (GET /orders/totals/ unbilled_total); cancelled: Σ qty ×
                                #   unit_price of all its lines (what was lost, before tax)
  amount_due: Decimal           # open / unpaid: still to collect = unbilled_total + its open
                                #   bills' amount due (as § Open orders list); paid / cancelled: 0.00
  currency_code: string
  payments: Array<{ method: "cash" | "upi" | "card", amount: Decimal }>
                                # Σ Payment.amount (tips not in it) per method over its non-void
                                #   bills' payments, biggest first; [] when none
  bill: { id: UUID, number: string, count: int } | null
                                # the bill to open in Bills & refunds: Order.invoice (last made),
                                #   else its lines' newest bill; count = its non-void bills
  minutes_to_paid: number | null    # paid: paid_at − its first line's created_at (any line),
                                #   1 decimal
  kitchen_minutes: number | null    # its longest counted kitchen send (service-speed.md rules:
                                #   cooked lines, Ready on every one, 30 s – 90 min), 1 decimal
  kitchen_slow: bool            # a cooked line (not void, cooking time on) with Ready tapped
                                #   later than its item's normal minutes + 5 (service-speed.md
                                #   § 2; no normal = never slow). A send over 90 min is not in
                                #   kitchen_minutes but its lines can still be slow
  discount: Decimal             # Σ discount_amount + line_discount_amount of its non-void bills;
                                #   open / unpaid add the bill preview's item discounts of its
                                #   unbilled lines; no non-void bill and not active (cancelled):
                                #   Σ its lines' discount_amount, complimentary (nc) lines left
                                #   out as on a bill; 0.00 when none
  voided_items: int             # how many of its lines are void (rows, not quantity; a
                                #   cancelled order: every line)
  reprints: int                 # Σ reprint_count of its bills (void ones too)
  sent_to_kitchen: bool         # a line has sent_at, or (lines older than sent_at) status
                                #   preparing / ready / served — void lines too (cancelled after
                                #   cooking started → red tag)
}
```

`meta`:

```
{
  count: int                    # rows matching every filter (= counts[state], else counts.all)
  limit: int, offset: int
  date_from: "YYYY-MM-DD", date_to: "YYYY-MM-DD", timezone: string
  counts: { all, open, unpaid, paid, cancelled }   # period + branch + kind + taken_by; state ignored
  summary: {                    # same scope as counts (state ignored)
    paid_total: Decimal         # Σ total of the paid orders' non-void bills (each bill once)
    paid_orders: int
    average_bill: Decimal | null    # paid_total / paid_orders (2 places); null with no paid order
    usual_minutes_to_paid: number | null   # median minutes_to_paid of paid orders
    usual_kitchen_minutes: number | null   # median of every counted kitchen send of these
                                           #   orders, whenever it was sent
    currency_code: string
  }
}
```

A fixed number of queries whatever the number of orders: 10 (counts, paid total, paid median,
the scope's cooked lines, the page + its lines, its bills + their payments, the shop's GST rate
for the bill preview, normal minutes) plus the shop's module switches, loaded once per request.
Code: `apps/reporting/orders_history.py` (kitchen helpers shared with `service_speed.py`).

**UI** (`/admin/orders`, sidebar **Orders**; design: the cards mockup of 2026-10-31):
- Tabs **All orders** (default) · **Open now** (the § Open orders list table; `?tab=open`).
  `/admin/open-orders` forwards to `?tab=open`; the dashboard's Open orders tile opens it too.
- Filters: **Dates** (DateRangePicker, Today first) · **Waiter** · state chips with
  `meta.counts` (All · Open · Unpaid · Paid · Cancelled) · kind chips (Table · Token · Parcel).
- Summary strip: Paid (N orders) · Average bill · Usual time to pay · Usual kitchen time.
- One card per order: place (`openOrderPlace`), state pill (Paid · UPI / Unpaid · 2 h /
  Open / Cancelled), number · waiter · time taken → paid, first items + "+ N more", item count
  and total, then tags: Done in N min · Kitchen N min (amber "slow") · Discount · N voided (red)
  · Bill reprinted N× · Bill printed · Sent to kitchen, then cancelled (red).
  A cancelled card leaves out "N voided" (cancelling voids every line).
- Tap a card with a bill → `/admin/bills?bill=<id>` (Bills & refunds opens that bill). No bill →
  not a link ("No bill yet" / "No bill (cancelled)").
- **Load more** below the cards (60 at a time).

## Service speed (2026-10-29)

Table time and kitchen time (Reports → **Service speed** tab, `GET /reporting/service-speed/`):
contract in **service-speed.md**.

## UI

Admin app `/reports`:
- **Branch** select: **All shops** · each active branch
- **From** / **To** date pickers (load on change)
- Presets: **Today** · **Yesterday** · **Last 7 days** · **This month**
- Panels: Sales · Payments (+ tips) · Floor now · Voids · Shifts · Low stock · Top items
- 2026-10-24: the **Dates** range picker (one button) replaces From / To + preset buttons; a
  **vs previous period** row (sales, bills, average bill with ↑ / ↓ %); **Sales by hour** bars;
  **Best sellers** and **Slow items**; a **Profit** tab: profit per item table (sortable by profit
  / margin / quantity), "No recipe" / "Cost missing" flags with a link to fix them, totals.
- 2026-10-30 (owner: "understand the value, not just a table"; design B of
  https://claude.ai/artifact/DFWpALq9V6DGqjxpkqGmRP, sizes kept as separate rows):
  - **Fact cards** above the item lists: *Star item* (top of `top_items_by_revenue`, its share of
    `items_sold.revenue`, plates) · *Many plates, little money* (up to 3 of `top_items` whose share
    of plates is ≥ 5 % and at least twice their share of money; card hidden when none) · *Not
    selling* (`unsold_items_count` + the first names from `slow_items`; "Every item sold" at 0).
  - **Best sellers, by money**: `top_items_by_revenue` as bars (longest = top row), plates under
    the name, money and % of item sales. An older API without it: `top_items` sorted by money.
  - **Slow items**: "Sold nothing (N)" as name chips (N = `unsold_items_count`, "+ k more" past
    the 10 rows), then "Sold only a little" (the `slow_items` rows above 0). A period shorter than
    7 days adds "check Last 7 days before taking an item off the menu".
  - **Staff**: one card per person (staff-sales.md rows, "Not recorded" last): sales + share of
    the shop's sales as a bar, bills, average bill ("best" on the highest when 2+ people billed),
    orders + cancelled, tips only when the shop had tips, then money taken per method — a method
    is shown only when the shop took any money that way (Cash reads "Cash in hand"); a line when
    the person took more or less than their own sales. A **Money check** card: sales vs money
    taken (✓ when equal), money per method, and the methods that had ₹0 named in one line.
  - **Sales by hour** (fix, 2026-10-30): drawn at the panel's measured width, never zoomed (text
    11 px, chart 180 px tall, bars ≤ 24 px); hours = first to last hour with a bill, widened with
    quiet hours to **at least 6** (later side first, inside 12 am – 11 pm). Hour slots ≥ 28 px:
    a narrow panel (phone) scrolls the chart sideways; every hour is labelled when slots are
    ≥ 34 px or ≤ 12 hours show, else every other hour.
- **Download CSV** — summary + top items  
  (`meelmate-report-FROM_TO.csv` or `meelmate-day-DATE.csv` when single day; branch code in filename when scoped)

## Print sales statement (2026-11-15)

Client ask (Mazak): "print a sales statement daily, weekly, monthly, and for a from–to range".
Reports → **Print** (next to Download CSV, Sales tab data, any Dates range incl. one day or a
custom from–to) opens a **Sales statement** preview on the page with **Print now** / **Close**.
**Print now** = browser `window.print()` (no print-agent job kind: old print apps would not
know one). Print hides the app; the sheet is one narrow column (72 mm, `@page` margin 3 mm,
size auto) so it prints the same on 80 mm thermal paper and on A4.

Sheet (code: `lib/admin/salesStatement.ts` builds it, `components/admin/SalesStatement.tsx` draws it):
- Shop name (`shop_name`), branch when scoped, "SALES STATEMENT", From – To (one day: the
  date alone), printed at (shop time zone, 12-hour).
- Sales: Bills · Item sales (`subtotal`) · Discounts (`discount_total`, only when > 0) ·
  GST (`tax_total`, only when > 0) · Bill total (`sales_total`) · Refunds
  (`credit_notes_total`, only when any credit note) · **Net sales** (`net_sales_total`).
- Money received: Cash · UPI · Card (always, 0 too) · Total (`payments_total`) · Tips (only
  when > 0).
- Items sold: every `item_sales` row (name with its size, qty, amount), most money first, long
  names wrap; an older API without `item_sales` prints `top_items_by_revenue` with "Top 10
  only". None: "No closed bills". Item amounts are bill-line totals (with GST, before
  discounts, as `top_items`), so a line under the list says "Item amounts include GST" /
  "… are before discounts" when the period has GST / discounts.
- Money in the shop's `currency_code` (`formatCurrency`), never a fixed symbol.
- Gate: the Reports page itself (`reports.sales`, owner / manager); no new endpoint.

### Print on bill printer (2026-11-15, print app 1.3.0)

Asked: at Mazak, 80 mm + Print now opened the computer's print window, and the KP307 (driven by
the print app over USB) is not a Windows printer there. The 80 mm preview gets a second button,
**Print on bill printer**, which sends the same sheet to the print app (no print window).

- `POST /api/v1/reporting/statement/print/` (owner / manager, `Cap.REPORTING_READ`, module
  `reports.sales`; request branch via `X-Branch-Id` / default picks the printer). Body = the sheet
  the web already built:
  ```
  { shop_name, branch_name?, period_lines: string[1..3], printed_at,
    sections: [{ heading, rows: [{ label, value, strong? }] }]   # 1..4 sections, ≤ 20 rows each
    items: [{ name, qty, amount }]  (≤ 600), items_heading?, items_note?, items_top_only? }
  ```
  Every string ≤ 120 chars (names ≤ 160); anything else → 400 `validation_error` naming the
  field. Nothing is computed or stored besides the job.
- → `{ status: "queued" | "browser", reason: null | "printers_off" | "no_bill_printer" |
  "print_app_too_old", job_id, min_print_app: "1.3.0" }`. Same route rules as the expense voucher
  (Bills station of the branch, `bill_printer_agents`), gated to print app ≥ **1.3.0**
  (`SALES_STATEMENT_AGENT_VERSION`). `browser` → the web says why and keeps **Print now**.
- Job kind **`sales_statement`** (payload above + `doc: "sales_statement"`, `title:
  "SALES STATEMENT"`), routed like a bill, never in `LEGACY_AGENT_KINDS`, one copy, no logo.
- Print app 1.3.0 lists `sales_statement` in `kinds=` and prints: shop name, branch, SALES
  STATEMENT, period lines, printed at, each section (heading, label-left / value-right, strong
  rows bold), items (name wrapping, then qty and amount right), the note, "Printed from MeelMate".
  ASCII only (₹ prints as "Rs."), like bills. A long item name gets its own line, qty and amount
  right-aligned under it.

### Paper choice (2026-11-15, follow-up)

The preview has two buttons, **80 mm bill printer** / **A4 paper** (`aria-pressed`); the screen
preview shows the picked layout. The pick is remembered on that PC (`localStorage`
`mm.admin.salesStatementPaper` = `"80mm"` | `"a4"`, read / written in try/catch; anything
else or no storage = 80 mm). Same data and notes on both.
- **80 mm**: one 72 mm column, `@page` size auto, margin 3 mm. Printed (not on screen) in pure
  black, bold, 14 px (headings 17 px, small lines 13 px), solid black rules (2026-11-15: thin
  grey-edged 11–12.5 px letters came out faint on thermal paper through the print window).
- **A4**: `@page` size A4, margin 14 mm; the sheet fills the page width. Bigger heading (shop
  name, branch, SALES STATEMENT, the date or From – To, printed at). Sales and Money received
  side by side (stacked when the screen is narrow). Items sold is a table Item · Qty · Amount
  with right-aligned tabular numbers; its header repeats on every printed page and a row never
  splits across pages. `item_sales` has no separate size (the size is part of the bill-line
  name, e.g. "Alfaham (Quarter)"), so there is no Size column: the name prints as is. Ends with
  "Printed from MeelMate"; page numbers in the page's bottom-right margin where the browser
  supports CSS page margin boxes (Chrome / Edge 131+), else none.

## Out of this slice

- Server-side CSV endpoint, daily breakdown series chart, waste COGS % of sales

Low-stock alert contract: `docs/v2/types/low-stock-alerts.md`.
