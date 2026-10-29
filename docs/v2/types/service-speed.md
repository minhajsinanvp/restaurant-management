# Service speed — table time, kitchen time, late kitchen tickets

Asked 2026-10-29 (owner): Admin → Reports gets a **Service speed** tab (design
`docs/v2/design/service-speed-report.html`, artifact https://claude.ai/artifact/1wsGikTyHNcVEgjZTRKSQp).
Owner's choices:
1. Table time starts at the **first item sent to the kitchen** (not when the table was opened).
2. A dish's normal time is **learned from the shop's last 30 days**; a new shop can **import one
   Excel sheet** (item → minutes) after adding its menu.
3. Any item can have **Cooking time on / off** (drinks, ready snacks like parippu vada, bottled
   water…), switched easily from the menu list or the sheet.
4. The kitchen screen ticket **turns red when it is late**.

Plan modules: report → `reports.sales` (as the other report tabs); kitchen times need `orders.kds`
(no kitchen screen → no Ready tap → no kitchen time; the tab says so). Tenant scoped everywhere;
branch scope like `GET /reporting/day/`.

## 1. Saved times (orders)

`OrderLine` gains two nullable fields (migration, no backfill — kitchen time starts on release day):

```
sent_at:  datetime | null   # when the line went to the kitchen (pending → preparing). Every line
                            # fired by one send_to_kitchen gets the SAME timestamp (one "send").
ready_at: datetime | null   # first time the line reached ready (KDS Ready) — or served, when a
                            # screen bumps straight to served. Never moved later; a recall
                            # (ready → preparing) clears it, the next Ready sets it again.
```

- Set by `orders.services.send_to_kitchen` (every path: Send kitchen, quick sale, checkout, offline
  replay) and `set_line_status`. Void keeps both (void lines are never counted).
- API: `OrderLine` JSON adds `sent_at`, `ready_at` (ISO or null) — read-only.

## 2. Menu: cooking time on / off, normal minutes

`MenuItem` gains:

```
cooking_time: bool = true       # false = no cooking (drinks, ready snacks, packaged): left out of
                                # kitchen time, its KDS line never makes a ticket late
cook_minutes: int | null        # the shop's own normal minutes (typed or imported); 1–180
```

- **Superadmin only since 2026-10-29 (§ Superadmin cook times).** The shop's item JSON still shows
  both (read-only); a shop `POST /catalog/items/` or `PATCH /catalog/items/<id>/` that would
  **change** `cooking_time` or `cook_minutes` is refused whole: 403 `managed_by_support` ("Cooking
  times are set by MeelMate support."), nothing saved. Sending the current value (an older Admin
  page) is ignored, so the rest of the save goes through. A new item gets `cooking_time` true,
  `cook_minutes` null.
- **Normal minutes** (used by the report and the KDS):
  `learned` = median of `ready_at − sent_at` (minutes, 1 decimal) of this item's lines sent in the
  last 30 days, when there are **≥ 5** such lines (void left out, < 30 s and > 90 min left out);
  else `cook_minutes`; else none (the item never counts as late). Item JSON adds read-only
  `normal_minutes: number | null` and `normal_source: "learned" | "set" | null`.

### Sheet (Excel) — superadmin: `GET /ops/tenants/<id>/cook-times.xlsx`, `POST /ops/tenants/<id>/cook-times/`

The shop's `GET /catalog/items/cook-times.xlsx` / `POST /catalog/items/cook-times/` answer 403
`managed_by_support` for every role since 2026-10-29.

- Download: one sheet, one row per active menu item, columns **ID** (hidden-safe, keep it),
  **Item**, **Category**, **Cooking time** (Yes / No), **Minutes** (blank = learn from sales),
  **Learned now** (read only, info). File name `meelmate-cook-times-<shop>.xlsx`.
- Upload: multipart `file` (.xlsx or .csv, the same columns; header row required). Rows match by
  **ID**, else by exact item name (case-insensitive) when unique. Per row: Cooking time Yes / No /
  blank (= unchanged); Minutes 1–180 / blank (= clear, learn) / anything else = row error.
  All-or-nothing: any row error → 400 `sheet_errors` with `[{row, message}]`, nothing saved.
  Success → `{updated: int, unchanged: int}`; audited `catalog.cook_times_import` on the shop,
  actor = the superadmin.
- Library: `openpyxl` (backend requirements) reads / writes .xlsx.

## 3. Report — `GET /api/v1/reporting/service-speed/`

Params exactly as `day/`: `from`, `to` (YYYY-MM-DD, shop timezone, inclusive), `branch` (optional, same
handling); the response echoes `date_from` / `date_to` like DayReport.

```
ServiceSpeed {
  date_from, date_to, timezone, branch | null, branch_scope   # as DayReport
  table: {
    tables: int                       # dine-in visits counted
    usual_minutes: number | null      # median
    compare_usual_minutes: number | null   # same-length period right before (as DayReport.compare)
    buckets: { under_30: int, m30_60: int, m60_90: int, over_90: int }
    by_hour: Array<{ hour: int, tables: int, usual_minutes: number | null }>   # hour of START
    longest: Array<{ order_id, order_number, table_label, started_at, paid_at, minutes,
                     bill_total: Decimal, waiter: string | null }>             # top 5
  }
  kitchen: {
    available: boolean                # false when the shop has no orders.kds module
    sends: int                        # kitchen sends counted
    left_out: int                     # sends dropped (< 30 s, > 90 min, Ready never tapped)
    usual_minutes: number | null      # median send time
    compare_usual_minutes: number | null
    on_time_percent: number | null    # sends whose every cooked line was ready ≤ its normal + 5 min
    by_hour: Array<{ hour: int, sends: int, usual_minutes: number | null }>   # hour of sent_at
    slow_items: Array<{ menu_item_id, name, normal_minutes, normal_source,
                        usual_minutes, late_percent, made: int }>              # top 10 by late %
  }
}
```

**Table time** (one row per dine-in visit = order with a table, not cancelled / merged, whose
LAST bill closed in the range):
- start = earliest `sent_at` of its lines; older orders without any `sent_at` (or a shop without a
  kitchen) → the first line's `created_at` (first item added).
- end = `closed_at` of the order's last closed bill.
- Joined tables count once (the primary order); a moved table keeps its order = one visit.
- Left out: under 5 min or over 4 h. Takeaway and Counter (no table) never count.

**Kitchen time** — one row per *send* = the lines of one order with the same `sent_at`:
- cooked lines = not void, `menu_item.cooking_time` true; a send with no cooked line is left out.
- send minutes = latest `ready_at` of its cooked lines − `sent_at`; any cooked line without
  `ready_at` → left out (Ready never tapped); under 30 s or over 90 min → left out (`left_out`).
- on time = every cooked line `ready_at − sent_at ≤ normal + 5 min` (lines with no normal pass).
- slow_items: items with ≥ 3 cooked lines in the range; `late_percent` = lines over normal + 5.

Medians, buckets and hours are worked out in Python over one query per part (a fixed number of
queries whatever the counts; tests pin it).

## 4. Kitchen screen — late tickets

`GET /orders/kds/` lines add `sent_at` and `normal_minutes` (`null` when cooking time is off or no
normal). A ticket (one send on the card, or the whole card) is:
- **due** (amber edge, "Due") once now > `sent_at` + the largest `normal_minutes` of its cooked lines
  not ready yet;
- **late** (red card, "Late 6 min") once now > that + 5 min.
- Each card shows its age since the oldest unready send ("12 min"), ticking every 30 s. Lines with
  cooking time off never make a card due / late. Nothing changes for a card with no normal times.

## 5. Admin UI

- **Reports → Service speed** tab: Table time tiles (usual, tables, lunch / dinner rush from
  `by_hour`), by-hour bars, length buckets, longest 5 (tap → the bill); Kitchen time tiles (usual,
  on time %, slowest hour, sends + left out), slow dishes table, by-hour bars. `kitchen.available`
  false → "Needs the kitchen screen". Kitchen numbers start on release day (note on the tab).
  The tab shows only when the shop has **Tables** (`tables.floor`) or the **Kitchen screen**
  (`orders.kds`) on (2026-10-29): with neither (counter / takeaway only) both halves are empty, so
  the Reports page keeps just Sales (and Profit per item); Sales alone shows no tab bar. The API
  itself is unchanged.
- ~~**Menu**: Cooking time switch per item, Normal minutes in the drawer, Cook times sheet~~ —
  removed from shop Admin on 2026-10-29 (user: "cook time … in the superadmin only"); see below.

### Superadmin cook times (2026-10-29)

Superadmin → shop → **Cook times** tab (next to Details, Modules, Printers). Platform superuser only
(`IsPlatformSuperuser`); the shop never sees it.

- `GET /ops/tenants/<id>/cook-times/` →
  ```
  { kitchen_screen: bool,               # the shop's orders.kds switch; false → the tab says
                                        # "Needs the Kitchen screen: nothing is measured"
    items: [{ id, name, category_name, cooking_time, cook_minutes,
              normal_minutes, normal_source,          # as the item JSON
              learned_minutes: number | null,         # learned median (≥ 5 lines in 30 days)
              learned_lines: int }] }                 # active items, menu order
  ```
- `PATCH /ops/tenants/<id>/cook-times/<item_id>/` `{ cooking_time?: bool, cook_minutes?: int | null }`
  (1–180, null = learn; at least one key, else 400) → that item's row as above. Another shop's or
  an inactive item → 404. Audited `catalog.item.update` on the shop (before / after, actor = the
  superadmin) when something changed.
- `GET /ops/tenants/<id>/cook-times.xlsx` / `POST /ops/tenants/<id>/cook-times/` (multipart `file`):
  the sheet above, same rules and answers.
- UI: Kitchen-screen note when off; **Download sheet** / **Upload sheet** (row errors listed, nothing
  saved on error); one row per item: name + category, **Cooking time** switch (saves at once),
  **Minutes** box (blank = learn, Save when changed), "Learned 14 min (32 orders)" when known.

## Out of this slice

Table areas (no area field on tables yet — "By area" from the design waits), per-station kitchen
time, live alerts outside the KDS, history before release for kitchen time.

## Backend notes (2026-10-29, as built)

Additions and exact rules the sections above leave open. Code: `apps/orders/kitchen_times.py`
(normal minutes), `apps/catalog/cook_times.py` (sheet), `apps/reporting/service_speed.py` (report).

- **Times**: a screen bumping a line that was never sent (`pending` → preparing / ready / served
  through `POST /orders/lines/<id>/status/`) stamps its own `sent_at` then. A served → ready
  recall keeps `ready_at`. Migrations: orders 0015 (fields) + 0016 (partial indexes
  `(tenant, sent_at)` and `(tenant, menu_item, sent_at)`, built CONCURRENTLY), catalog 0012
  (fields + check constraint `cook_minutes` null or 1–180).
- **Item JSON** also carries read-only `learned_lines: int` — the item's usable lines in the last
  30 days (after the void / 30 s / 90 min cut), counted even under 5 — for the drawer's "(from 32
  orders)" / "learns after 5". `POST /catalog/items/` accepts `cooking_time` / `cook_minutes` too.
  Both are in the `catalog.item.update` audit before / after.
- **Normal minutes** are always as of now (the last 30 days from today), also in the report.
- **Sheet rights**: download and upload need menu write (owner / manager, `Cap.CATALOG_WRITE`).
  Download order = category order, then item order; `Learned now` is blank under 5 lines.
- **Sheet upload**: a column missing from the header = that value unchanged (a Minutes *cell*
  left blank = clear). The header needs ID or Item, and Cooking time or Minutes. Yes / No also
  takes y / n / true / false / 1 / 0; Minutes takes `12`, `12.0`, ` 7 `. Row errors (`row` = the
  sheet row number, header = 1): unknown / removed / other shop's ID, no or several items with
  that name, the same item twice, bad Yes / No, bad minutes, no ID and no name. At most 100 row
  errors are listed (then one `{row: 0, message: "…and N more rows to fix."}`). The file itself
  wrong (not .xlsx / .csv, unreadable, over 2 MB, over 3 000 filled rows, no usable header, no
  `file`) → 400 `validation_error` with `details.file`. Audit payload: file name, rows, updated,
  unchanged and up to 200 changed items with before / after.
- **Report**: JSON numbers for minutes and percents (1 decimal, half-up); `bill_total` a 2-place
  string; `started_at` / `paid_at` ISO (UTC, `Z`); `waiter` = the order's `taken_by` login name.
  Both `by_hour` lists have 24 rows (0–23; an empty hour: 0 and `usual_minutes` null). Branch
  scope filters `Order.branch` (table and kitchen). Additive keys: `compare: {date_from, date_to}`
  (the period compared with) and `table.left_out` (visits under 5 min / over 4 h).
- **Table time**: the end also looks at `Order.invoice` (the last bill made) besides the bills
  holding the order's lines; the start counts void lines' `sent_at` too (the guests ordered then).
  `longest`: longest first (ties: earlier paid).
- **Kitchen time**: a send with no cooked line (drinks only) is not a kitchen send — counted in
  neither `sends` nor `left_out`. `on_time_percent` is over the counted sends. `slow_items` uses
  every timed cooked line (Ready tapped, 30 s – 90 min) in the range, also lines whose send was
  left out; `late_percent` is 0 for an item with no normal (it can never be late; its
  `normal_minutes` is null); order: late %, then items with a normal, then slowest
  `usual_minutes`, then name. The numbers are worked out even
  when `available` is false (a shop that switched the kitchen screen off still sees its history).
