# Owner tabs in the phone app — MeelMate ERP V2

_2026-11-15. Phone app only (`meelmate-app`, branch `feature/owner-tabs`). No server change:
every call below already exists._

## Who sees what

One app for everyone. After sign-in the role picks the first screen:

| Role | First screen |
|---|---|
| `owner`, `manager` | **Owner** screen: bottom tabs Today · Bills · Menu · More |
| everyone else | **Floor** (unchanged) |

An owner reaches the Floor from More → Take orders; Back returns to the tabs.
The server still decides every right (Cap checks); the app only picks the layout.

## Tabs and the calls they use

| Tab | Call | Notes |
|---|---|---|
| Today | `GET /reporting/day/?from=&to=` (reporting.md) | Range chips Today · Yesterday · Last 7 days, dates in the shop timezone. Sales, bills, average bill, vs the days before (`compare`), Cash / UPI / Card, voids, open orders, low stock, sales by hour, top items. Refresh every 60 s while on screen + swipe down. |
| Today › Last 7 days | `GET /reporting/day/?from=<today-6>&to=<today>` → `by_day` (reporting.md, 2026-11-15) | Bars per day, today orange, tap a bar for sales / bills / avg; total + change vs the week before; best / slowest day. Hidden while the server has no `by_day`. |
| Today › Needs a look | `GET /audit/logs/?from=&to=&page_size=200` (audit.md § Needs a look) | Rows with `needs_look` ≠ "". 403 (Audit log module off) → card hidden. `{m:}` tokens → money with `meta.currency_code`. |
| Bills | `GET /billing/invoices/?status=&from=&to=&q=&limit=30&offset=&totals=1` (billing.md § Bill history) | Filters All · Unpaid (`open`) · Paid (`closed`) · Void (`void`); same range chips; search box = `q`. Tap → Receipt screen (Reprint already there). |
| Menu | `GET /catalog/items/`; `PATCH /catalog/items/<id>/ {is_available}` / `{base_price}`; `PATCH /catalog/variants/<id>/ {price}` (catalog.md, item-availability.md) | Category pills + search. Switch = Available / Not available. Tap the price → sheet to change it (each size when the item has sizes). Needs `Cap.CATALOG_WRITE` (owner / manager). |
| Expenses | expenses.md (§ Expenses tab below) | Only while `expenses.book` is on. |
| More | — | Switch shop, Add another shop, Start billing, Account ("Account and attendance" only when the shop shows attendance), Sign out. |

## Module switches

Tabs follow the shop's `features` from `GET /tenant/me/` (plan-modules.md § Server gating map):
Bills needs `billing.bills`, Menu needs `catalog.menu`, Today and More always show. Without
`reports.sales` the Yesterday chip is hidden (the server answers only today / last 7 days).
Open orders links to Bills only while Bills shows. While `/tenant/me/` loads, module tabs wait;
if it fails, every tab shows and the server's 403 still guards it.

Menu: turning a dish **off** asks "Turn off X?" (Keep on / Turn off); turning it on is one tap.
The "X: available." note hides after 3 s.

## Expenses tab (2026-11-15)

Shown only while the shop has `expenses.book` on, before More (Mazak: Today · Expenses · Menu · More).
Calls (expenses.md): `GET settings/` once (its `today` = the shop's business day, `permissions`),
`GET types/`, `GET /expenses/?from=&to=&status=all&q=` (list + `meta.totals`), `GET report/`
(owner / manager: Sales − Expenses = Left card), `GET paid-to/` (suggestions), `GET /staff/`
(salary staff, owner excluded), `POST /expenses/` (one `client_uuid` = `Idempotency-Key` per open
sheet), `POST <id>/cancel/`, `POST|PATCH types/`.

- Range chips Today · Yesterday · Last 7 days from the server's `today`; search box = `q`.
- Cards: Sales − Expenses = Left (manage only); Paid out (Cash / UPI / Total, cancelled count not counted).
- Rows: type · paid to (salary: Salary · name · month), voucher number, time, who entered; a
  cancelled one struck through. Tap → details with **Cancel voucher** or **Correct** (both need a
  reason; presets Wrong amount / Wrong type / Entered twice / Wrong paid by). An entry is never
  edited on the server: Correct cancels it and opens a new voucher filled with the old values.
- + Add expense: type chips, amount, Cash / UPI, paid to with suggestions, note; the salary type
  (owner only, `permissions.salary`) asks staff + month (this / last month) instead of paid to.
- Types (owner / manager): add, rename (tap the name), hide / show switch; nothing is deleted.

## Reports tab, Billing button, Quick bill (2026-12-03)

App `feature/owner-reports` 939a5c7 (1.8.15). Tab order: Today · Reports · Bills · Menu · Expenses · More.

- **Reports** (needs `reports.sales`): date dropdown Today, Yesterday, This week (Mon start), Last week,
  This month, Last month, Last 3 months (90 days), Custom (calendar, ≤ 93 days); "today" = business
  day. Cards from `GET /reporting/day/`: Sales (bars per `by_day`; a month vs the same days last
  month = a second day report, else `compare`), Busy hours (`by_hour`, Money / Bills switch, tap an
  hour), Most selling (`by_item`, Plates / Money, category chips; older server → printed-name rows,
  no chips), Slow dishes (`slow_items`, `unsold_items_count`), Sales vs expenses (`GET
  /expenses/report/` `by_day`, only with `expenses.book`). A sold dish that is no longer on the menu
  is tagged **Old menu** (`by_item.is_active` false, or its printed name is not on today's menu):
  Mazak re-entered its menu in Dec 2026, so "Madhooth Chicken Quarter" and "madhooth chicken qrtr"
  both sold.
- **Billing** (header + More → Start billing) opens **Tables** (Floor) when `tables.floor` is on,
  else **Quick bill**. No list: "pay later" is Quick bill's Print bill.
- **Quick bill** (phone): `POST /orders/quick-sale/` (quick-bill.md) with one `client_uuid` /
  `Idempotency-Key` per bill. Tiles (search, ★ Top from `/catalog/items/top/`, categories); one-size
  dishes add in one tap with that size, 2+ sizes or a must-pick add-on group open the size picker.
  **Eat here / Takeaway** = `is_parcel` (PARCEL on the KOT, packing charge). Print bill = `bill`,
  Cash / UPI = `pay`. `expected_total` is sent only when the phone's sum is the bill total (not
  registered / composition / GST inside prices, and no packing): a 409 `total_changed` shows the real
  total and the next tap sends it. No card on the phone yet.
- **Printer pill** (Today, Quick bill): `GET /print-jobs/agents/`, the web POS rule: Printer ready /
  Printer offline + reason / Print app offline; none when the shop has no print app (403/404 or all
  `prints_nothing`). Phones never print themselves.
- **Back** returns where you came from: the Floor shows ‹ when it was opened (owner Billing); a
  ticket goes back to Quick bill or the Floor; a paid bill skips its closed ticket.
- Owner pop-ups pad for the nav bar and the keyboard (`useSheetBottomPad`): the app is edge-to-edge,
  so Android no longer resizes for the keyboard.

## Saved shops (shop switcher)

A login belongs to one shop on the server (`User.tenant`, username `slug__login`), so there is
no cross-shop owner account. The phone keeps one saved sign-in per shop instead:

- Keychain service `meelmate.pos.saved_shops`: JSON array of `{slug, token, user, branchId, shopName}`.
- An owner / manager sign-in adds or replaces that shop's entry.
- Switch shop = make that entry the current session (no password). The first call that gets a
  401 clears it like any expired token; the app then drops the entry and asks to log in to that shop.
- Add another shop = shop code + login, the current shop stays saved.
- Sign out removes only the current shop from the list (its token is revoked on the server).
- White-label builds (one baked shop code) show no switcher.

## Out of this slice

Staff / attendance approvals, day close, stock, one owner login across shops (needs a server
account model), push alerts.
