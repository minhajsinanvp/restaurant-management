# Quick bill (counter mode) — MeelMate ERP V2

Counter billing in 2–3 taps: tap items, then **Cash** or **UPI**. The bill is made, paid,
closed and printed in one call. For counter shops (tea, juice, bakery, small hotels) and any
shop's counter device. Asked 2026-10-24; small-shop audit §2.1
(`brain/audits/SMALL_SHOP_2026-10-23.md`).

Two ways to sell (both asked 2026-10-24):
- **Pay now**: items → Cash / UPI → closed bill prints.
- **Bill first, pay later**: items → **Print bill** → the customer gets a pre-bill (total +
  UPI QR) → later, from **Unpaid bills**, Cash / UPI → the tax invoice prints. The fiscal
  number is still given at close (invoice-numbering.md), so the first slip is a
  "PRE-BILL (NOT A TAX INVOICE)" (receipt.md).

Feature key: `billing.pos` (no new module).

## API

```
POST /api/v1/orders/quick-sale/
  perms: Cap.ORDERS_WRITE; actions "pay" / "bill" also need billing rights
         (billing_permissions.user_can_create_bills → 403 bill_forbidden)
  headers: Idempotency-Key (optional; the POS sends it, offline replays always do)
  body: {
    client_uuid?: UUID          # a repeat returns the first sale, never a second one
    lines: [                    # 1–100
      {
        menu_item_id: UUID,
        variant_id?: UUID | null,
        quantity?: decimal      # > 0, ≤ 999; default 1 (like POST /orders/<id>/lines/)
        modifier_option_ids?: UUID[],
        kitchen_note?: string,
      }
    ]
    action: "pay" | "bill" | "hold"
    payment?: {                 # required for action "pay", refused otherwise
      method: "cash" | "upi" | "card",
      reference?: string        # ≤ 64, UPI txn id / last 4
    }
    expected_total?: decimal    # the total the cashier showed; differs → 409 total_changed
    is_parcel?: bool = false    # parcel packing charge when the shop has it on
    table_label?: string = "Counter"   # ≤ 64; blank → "Counter"
  }
  → 201 { order: Order, invoice: Invoice | null }, meta.replayed = false
    (replay of a used client_uuid → 200, same shape, meta.replayed = true;
     an Idempotency-Key replay returns the stored 201 with meta.replayed = true)
    meta.pre_bill_job_id: string | null   # 2026-10-30: `bill`'s queued pre-bill slip; null when
                                          # nothing was queued (no bill printer, bill printing
                                          # off), for pay / hold and on a client_uuid replay
```

Fields the counter uses: `order.number`, `order.token_number` / `token_label`,
`order.status` (`billed` after pay), `invoice.number` (fiscal after pay, `OPEN-…` after
bill), `invoice.status`, `invoice.total`, `invoice.amount_paid`, `invoice.amount_due`,
`invoice.currency_code`, `invoice.payments[]`.

### Behaviour

All of it runs in **one transaction**: any error saves nothing (no order, no token, no bill).

1. `client_uuid` already on an order of this shop → return that order and its bill.
2. Create a takeaway order (no table): `table_label`, a token when the shop has tokens on
   (takeaway-tokens.md), `taken_by` = acting staff (staff-sales.md), `is_parcel` from the body.
3. Add each line with the same checks as `POST /orders/<id>/lines/`: item available
   (item-availability.md), modifiers valid (modifiers.md), stock (recipe gate).
4. **`pay` and `bill`:**
   1. **Kitchen.** Fire the lines when the shop uses a kitchen: the kitchen screen module
      (`orders.kds`) is on, or KOT printing is on (`print_kot_on_send`). The KOT prints as
      usual. The kitchen screen keeps the order until each line is bumped, the same as a
      pay-first café (kds.md). No kitchen → the lines stay `pending` on the billed order.
   2. **Bill** every line (`Invoice.client_uuid` = `client_uuid`). `expected_total` given and
      ≠ the bill total → **409 `total_changed`**, `details: { total, expected_total }`.
   3. `bill` stops here: the bill stays **open** and a pre-bill (`receipt.md`, UPI QR) goes
      to the bill printer when bill printing is on (`print_bill_on_close`). That print job
      never counts as the bill's original (`printjobs.services.agent_issued_bill_original`),
      so the tax invoice printed at close is still the ORIGINAL: the job is linked to the
      **order only** (`invoice_id` null), its payload says `is_provisional: true`, and a
      pre-bill payload is never treated as the original, never demoted to DUPLICATE and
      never printed in `copies` (print-jobs.md § Pre-bill job).
   4. `pay`: **Pay** the full amount due: `method`, `reference`, payment key `qs:<client_uuid>`
      (or `qs:<invoice id>`). Audited `invoice.payment`; cash opens the drawer (print-jobs.md).
      Nothing due (a 0 total) → no payment row.
   5. `pay`: **Close**: fiscal number (invoice-numbering.md), stock deduction, bill print
      (`print_bill_on_close`), audit `invoice.close`, order → `billed`.
5. **`hold`**: order + pending lines only. Nothing is fired or billed;
   the POS opens `/pos/ticket/<id>` for discounts, buyer GSTIN, split or part payments.

### Errors

| Status | Code | When |
|---|---|---|
| 400 | `validation_error` | no lines, > 100 lines, bad quantity, bad action / method, `payment` missing for `pay` or sent for `bill` / `hold` |
| 400 | `item_unavailable` | an item is "Not available" or removed; `details.menu_item_id` |
| 404 | `not_found` | item or variant not in this shop; `details.menu_item_id` or `details.variant_id` |
| 400 | `order_error` / `billing_error` | stock, closed day, other service refusals (`order_error` up to the bill, `billing_error` for payment / close) |
| 403 | `bill_forbidden` | `pay` / `bill` and the role can't bill (`hold` is still allowed) |
| 409 | `total_changed` | `expected_total` ≠ bill total; `details: { total, expected_total }`, `total` is the real one |
| 409 | `invoice_closed` / `invoice_void` / `idempotency_conflict` | `conflict_response` from the payment / close services (not expected on a fresh sale) |

Validation runs first, then billing rights, then the `client_uuid` replay check.

```
GET /api/v1/billing/invoices/unpaid/
  perms: billing rights (user_can_create_bills → 403 bill_forbidden)
  query: branch from X-Branch-Id like the rest of the POS
  → 200 [UnpaidBill]          # open bills of this branch, oldest first, max 100
    meta: { count, limit: 100 }

UnpaidBill {
  id: UUID                    # invoice id
  number: string              # provisional OPEN-… (bills opened before invoice-numbering keep their legacy number)
  order_id: UUID | null
  order_number: string        # ORD-0042
  label: string               # order table_label ("Counter", "T4", "Parcel · Ali"); "" without an order
  token_number: int | null    # only while the order is takeaway (same rule as the receipt)
  total, amount_paid, amount_due: decimal
  currency_code: string
  created_at: datetime
  taken_by: StaffRef | null   # staff-sales.md
  pre_bill_printed_at: datetime | null   # § Printing when a bill is paid
}
```

Every open bill (tables too, so a waiter's table bill can be paid at the counter). The order
is the one linked to the bill (`Order.invoice`), else the order of its first line (split
bills); a direct bill has `order_id: null`, `order_number: ""`. Loaded in a fixed number of
queries (no query per bill).

```
POST /api/v1/billing/invoices/<id>/settle/
  perms: billing rights
  headers: Idempotency-Key (optional)
  body: { method: "cash" | "upi" | "card", reference?: string (≤ 64), expected_due?: decimal }
  → 200 Invoice (closed), meta: { already_closed: bool, bill_print_skipped: bool }
  errors: 400 validation_error · 400 billing_error · 403 bill_forbidden · 404 not_found ·
          409 total_changed (details { amount_due, expected_due }) · 409 invoice_void
```

Pay whatever is still due and close the bill, in one transaction (the ticket's two calls
**Pay due · close**, made atomic). Payment key `settle:<invoice id>`, so a repeat never pays
twice; settling a bill that is already closed returns it unchanged. `expected_due` ≠ due →
409 `total_changed` (`details.amount_due`). Audits, drawer kick, stock, fiscal number and the
bill print are the same as the separate calls. A void bill → 409 (`conflict_response`).

## POS: `/pos/counter`

**Opening.** `/pos` and login go to `/pos/counter` when this device last used it, else when
Tables (`tables.floor`) is off and the role can bill; otherwise Floor. Every POS screen has the
same top bar (§ Top bar and bill strip): **Billing** (this screen), **Floor**, **Open orders N**,
**Bills**, **Day**. The last of Billing / Floor tapped is kept per device
(`localStorage meelmate.pos.home` = `counter` | `floor`). A role that can't bill is sent to Floor.

**Layout.** Category chips with full names · search · menu | cart, full screen width. The
menu has two looks, the same rule for every shop (2026-10-24, option B of
`docs/v2/design/quick-bill-no-photo-tiles.html`):
- **Menu list** when fewer than half of the shop's items have a photo
  (`lib/pos/quickBill.ts` `prefersMenuList`): rows with name left, price right (".00" dropped,
  a **SIZES** tag for 2+ sizes, **OPTIONS** for a required choice), qty in the bill at the row
  start; in columns of ≥ 17 rem (3 at most). **All** with no search groups the rows under the
  category names, in chip order ("Other" last); a category or a search shows only the rows.
  Category rows, not newspaper columns (2026-11-01, user: "why the alignment of menu items is not
  correct"): each category name runs the full width and its rows fill a grid under it, left to
  right, so every row lines up with the one above and a name always heads its own rows. (CSS
  `columns` cut the stream into equal-height columns anywhere: bigdaycafe's 2nd burger landed alone
  at the top of column 2 with no heading.) A short category leaves its last grid line part empty.
- **Photo cards** otherwise: near-square tiles that grow with the screen, photo on top.
- Phones (≤ 600 px) always get rows (no photos). The cart is a sticky dock with the total and
  the Cash / UPI buttons.

**Adding.**
- Tap a tile → +1 in the cart at once. The same item + size + options merges into one row.
- The add-item sheet opens only when the item has 2+ sizes or a required option group.
- Long-press (½ s) or right-click a tile → the sheet (qty, size, options, kitchen note).
- Search: Enter adds the first match and clears the search, so `/ tea Enter / vada Enter F8`
  works from the keyboard.
- **Search order** (2026-10-24, `lib/pos/quickBill.ts` `searchMenu`): 1. the item's **short code**
  exactly (`MenuItem.short_code`, set in Admin → Menu, e.g. `12` or `KM`); 2. the **first letters
  of its words** ("km" → **K**anthari **m**andhi; "pam" → **P**eri peri **a**lfaham **m**andhi —
  the letters must start consecutive words); 3. a word **starting** with the text; 4. the name
  **containing** it. Case never matters. Within a rank, top sellers first, then menu order.
- **Top sellers** (2026-10-24): the first category chip, before **All**, lists the shop's most-sold
  items of the last 30 days, best first (`GET /catalog/items/top/`). Quick bill **opens on it** when
  it has at least 4 items, else on **All**. **All** and the categories keep the menu order (positions
  don't jump from day to day).

**Cart.** Rows with − qty + and remove. **Eat here / Takeaway** switch, always shown (F2
toggles; 2026-10-24, asked so a rush takeaway needs no Floor → New takeaway → ticket). Takeaway
sends `is_parcel: true` and `table_label: "Takeaway"`, so the KOT, kitchen screen and Unpaid
bills say Takeaway; packing is added only when the shop charges it (`packing_charge_enabled`,
server `packing_applies`). Eat here sends `table_label: "Counter"`. The switch goes back to
**Eat here** after every sale, so a dine-in guest is never charged packing by mistake.
Floor's **New takeaway** (F9) opens `/pos/counter?takeaway=1` (Takeaway already on) for roles
that can bill (`roleCanBill`); other roles keep the ticket flow.
The total is worked out on the device (`lib/pos/quickBill.ts`, the counter-sale case of
`billing/tax_engine.py`: no discounts, no service charge, same state), from the menu's
`tax_rate` / `packing_charge` and the shop's `tax_regime`, `prices_include_tax`,
`packing_charge_enabled`, `currency_code` (`GET /tenant/settings/`). The server checks it
(`expected_total`).

**Bill panel = receipt preview** (2026-10-24, design B of `docs/v2/design/quick-bill-designs.html`).
The cart is drawn as the slip: shop name, date and time, rows (name, options / note, − qty +,
amount), packing, GST, **TOTAL**. No paper switch here: the printer's paper (58 / 80 mm) is set by
support / superadmin on the print app, so the preview just fills the panel.

**Bill panel columns** (2026-10-31, user: "the app shows Item / Qty / Rate / Amount, show that in
the POS bill too"). The table bill panel (`TicketReceipt`) puts its rows under a sticky **Item ·
Qty · Rate · Amount** heading, the printed bill's columns (`receipt.md` § Bill looks). Rate = one
unit with its add-ons (`unit_price`), a plain number (`40.00`, no ₹ sign, like the paper); Amount
keeps ₹. Fixed column widths (`--qr-cols` from `--qr-qty-w`, `--qr-rate-w`, `--qr-amt-w` on
`.qr-slip`) so the heading and every row line up. **Counter** (`QuickReceipt`, also the ticket's
Edit items slip): its − qty + (~90 px) left a name ~65 px beside a Rate column at a 400 px panel
(4 lines for "Al Faham Mandi (Full)"), so (user's pick) it has an **Item · Qty · Amount** heading
(`.qr-slip--no-rate`) and every row's rate is a small grey **@ 220.00** line under its name (qty 1
too; was "@ ₹40.00" only when qty > 1). **Edit items** keeps its own rows (− qty + and a bin, no
heading); its new rows show the "@" line too.

**Slim panel** (2026-10-24, option B of `docs/v2/design/quick-bill-taller-bill.html`: a long bill
showed 2 items and hid the total). One header row: **Bill · N items** · a small **Eat here |
Takeaway** switch (F2) · **Clear**. The shop name is one line, rows use the plain font, and the
GST / **TOTAL** lines are pinned at the bottom of the slip while only the rows scroll (desktop;
phones scroll the page). Tiles are 76 px tall.

**Three equal tiles** under it: **Print bill** (F4, pay later) · **Cash ₹X** (F8) · **UPI ₹X**
(F9). Below them: **Card** · **Cash given…** · **Open as ticket**.

**Paying.** One tap on Cash / UPI / Card posts the sale (`action: "pay"`). Success → the cart
clears and a **Last bill** strip shows number · token · total · method · change, with **Print**
(receipt page) — the print agent already printed it when bill printing is on.

**Cash given…** (optional, display only) opens a row of chips for the next notes above the
total plus a typed amount → "Return ₹270". The payment is always the bill total.

**Print bill · pay later** (F4): `action: "bill"`. The cart clears and the bill joins
**Unpaid bills**. The bill is marked `Invoice.pay_later: true` (2026-10-29): the guest walked off
with it even when the slip never printed (printer offline), so leaving its ticket never discards it
and **Discard bill** needs the manager PIN, as for a printed bill (§ Leaving an open bill). Online, the panel then shows **that bill as printed**: no band above it (2026-10-30, § Edit items
on a printed bill), the slip (from the cart as sold) dimmed under a stamp that follows the print app
(§ Pre-bill slip: **PRINTING…**, then **PRINTED · NOT PAID** or amber **NOT PRINTED**) with its
own **Edit items** button top right (a tap anywhere on the bill does the same), and
the tiles become **Reprint** (receipt page) · **Cash** (F8) · **UPI** (F9), with **Card** and
**Cash given…** below. Cash / UPI / Card there settle this bill (`POST …/settle/`, `expected_due`
= its total). **New bill · keep unpaid** (Esc), or tapping any menu item, starts the next bill;
the printed one stays in Unpaid bills. Offline the bill has no id yet, so the panel keeps the
plain "Saved offline" strip.

### Pre-bill slip (2026-10-30)

Until then the Counter stamped **PRINTED** the moment Print bill was tapped, even with the
printer off (Mazak, 2026-10-30: the slip failed after 24 s, the screen still said PRINTED). Now
the stamp says what the print app answered, like the ticket's bill slip (print-jobs.md § POS
print status, `lib/pos/preBillSlip.ts`): the job id is quick-sale `meta.pre_bill_job_id`,
quick-edit's `meta.pre_bill_job_id`, or Reprint's `print_job_id`; the page polls
`GET /print-jobs/?order=<id>&kind=bill&limit=10` every 1.5 s while it is on its way.

| Slip | Stamp (second line) | Band | Last-bill strip |
|---|---|---|---|
| `pending` / `printing` | grey **PRINTING…** (Please wait) | time | "Bill printing… · ₹X — waiting for payment" |
| `printed` | red **PRINTED** (Not paid) | time | "Bill printed · ₹X — …" |
| `failed` | amber **NOT PRINTED** (`Printer offline` / `Print app offline` / `No print app` / `No answer` / `Print failed`, from `error_message`) | time · not printed — tap Reprint | "Bill not printed · ₹X — …" |
| nothing queued (`pre_bill_job_id` null) | amber **NOT PRINTED** (Tap Reprint) | as failed | as failed |

Nothing blocks: Cash / UPI / Card, New bill and Edit items work in every state, and the bill is
in Unpaid bills either way. **Reprint** queues a new pre-bill (or, with no bill printer, opens the
receipt page for browser print) and the stamp follows that one. A failed slip never prints later
by itself (print-jobs.md § Timeout: 5 s).

**Same stamp on the ticket** (2026-10-30, Mazak: Counter showed the stamp while the same bill's
ticket showed a red pop-up with the server's sentence). One helper, `preBillStamp()` in
`lib/pos/preBillSlip.ts`, gives the words for both screens; the ticket's bill picture
(`TicketReceipt`) takes the same grey / red / amber stamp and no pop-up opens on either screen
(print-jobs.md § POS print status → Bill slip). The reason is the **printer pill's word**: a slip
no print app took in 5 s carries the server's reason in brackets (print-jobs.md § Timeout), so
the stamp never says "No print app" while the pill says the app runs:

| `error_message` | Stamp second line |
|---|---|
| `… (printer offline[: <error>])`, or the app's own printer error (Bluetooth / USB not reachable …) | Printer offline |
| `… (print app offline)` | Print app offline |
| `… (no print app)` | No print app |
| `Timed out …` without a reason, `No reply from print agent …` | No answer |
| anything else | Print failed |

**Unpaid bills**: a **top-bar button** "Unpaid N · ₹total ▾" (orange; hidden when none; 2026-10-24,
it was a row above the menu and bill and cost them ~90 px of height; a bill unpaid for **30 min or
more** is **late**: its row turns red and the button adds "· N late", 2026-10-24) that opens the list
(`GET /billing/invoices/unpaid/`, every 8 s
while visible) with label · token · amount due · age, newest first (the customer at the counter
most likely got their bill a moment ago; day close still lists every open bill). Tap one → it opens
**on the bill panel** (below) → Cash / UPI / Card → `POST …/settle/` → the tax invoice prints (unless
§ Printing when a bill is paid skips it).
The ticket's top bar shows the same button (2026-10-29); picking a bill there opens
`/pos/counter?settle=<invoice id>`, and Quick bill puts that bill on the panel once its menu and list
are in (a bill paid meanwhile → nothing). The list is shared (`lib/pos/unpaidBills.ts`), so a switch
shows the button at once.

**A picked bill opens on the bill panel** (2026-10-30; asked on Mazak: the old pay sheet showed only
"Due ₹100" with no items, so taking the money there was confusing). Picked: the right bill area, and
a half-made new bill is **parked**, not cleared.
- The bill loads with its rows (`GET /billing/invoices/<id>/`, the call Edit items uses;
  `lib/pos/billEdit.ts` `loadOpenBill` + `billPicture`) and is drawn as the printed bill of § Print
  bill · pay later: meta row **Token 6 · Eat here · 18:01 · 5 h 27 min** (made at · how long it has
  waited), rows, GST (only when the device's figure comes to the bill's total; else Total only),
  **Total**, then **Paid / Due** when something is already paid. The stamp follows the bill's latest
  pre-bill slip (§ Pre-bill slip); with no slip on record it says **PRINTED** when
  `pre_bill_printed_at` is set, else amber **NOT PRINTED · Tap Reprint**. "Opening Token 6…" shows
  while it loads; a bill paid or cancelled meanwhile → "Token 6 · Counter was already paid or
  cancelled." and the list refreshes. Online only.
- Tiles **Reprint** · **Cash** (F8) · **UPI** (F9), then **Card · Split pay · Cash given… · New bill
  (Esc) · More** (More → **Open ticket**, **Show bill** = receipt page). Cash / UPI / Card / Split
  settle what is **due**. A tap on the bill (or its Edit items button) opens Edit items, as for a
  bill printed here; a bill without an order has no Edit items. **New bill** / Esc, or a menu tap,
  leaves it in Unpaid bills. A 409 `total_changed` (changed on a ticket) loads it again with
  "This bill changed — due is now ₹X. Check it and tap again."
- **Parked bill**: picking an unpaid bill while the cart has items puts the new bill aside (rows,
  Eat here / Takeaway, discount with the manager's approval, sale key, cash given). A thin strip
  above the slip says **New bill parked · 1 item · ₹95.00 — comes back after this bill** with
  **Bring back** (= New bill; greyed while Edit items is open). It comes back by itself, exactly as
  it was, once the panel is free: the unpaid bill paid (the ✓ Paid line stays above it), left with
  New bill / Esc, or not opened. A menu tap while the unpaid bill is on the panel carries on with
  the parked bill (the item joins it). Only one bill is parked; it is not kept over a reload (the
  cart never is). Edit items on another bill with unsaved changes → "Save or cancel the changes on
  Token 7 first."
- The old pay sheet (`SettleSheet`) is gone.
`/pos/counter?add=<menu item id>` (2026-10-30) comes from a menu tap on a paid Counter /
Takeaway ticket (§ Table bill panel): once the menu loads, Quick bill adds that item to the empty
cart as its own tap would (a sheet for sizes / options; an item gone or unavailable → nothing).

**Open as ticket**: `action: "hold"`, then opens `/pos/ticket/<id>`.

**Offline.** When the online attempt fails with a network error the sale is queued as one
outbox job (`order.quick_sale`, same `client_uuid`, **without** `expected_total` so a replay
can't be refused for a price change). The strip says "Saved offline — bill number and print
after sync". The job counts as a money job in the queue (offline.md).

**409 `total_changed`** → the shown total becomes `details.total`, with "Total is now ₹X —
tap again".

## Short codes and top sellers (2026-10-24)

`MenuItem.short_code: string` — 0–8 letters / digits, stored upper case, blank = none; unique per
shop when set (400 `validation_error` `details.short_code` "Another item already uses this code").
On the catalog item read / create / update (catalog.md), on `GET /catalog/items/` for the POS and
in the offline menu cache. Admin → Menu → item: **Short code** field.
- Input is trimmed and upper-cased (" km " → "KM"); `""` or `null` clears it. Only A–Z / 0–9:
  anything else → 400 `details.short_code` ["Use letters and digits only."]; more than 8 →
  ["Use at most 8 letters or digits."]. Errors come as DRF lists:
  `details.short_code: ["Another item already uses this code"]`.
- Unique per shop (case never matters, it is stored upper case), by the serializer and a partial
  unique index `catalog_menuitem_tenant_short_code_uniq` (`tenant, short_code` where not blank);
  a race that slips past the check gets the same 400. Any number of items may have none. Another
  shop may use the same code.
- **Removing an item** (`DELETE` or `is_active: false`) clears its code, so a new item can take
  it (the admin menu doesn't list removed items).
- Audited with the item (`catalog.item.update`, `short_code` in before / after).

```
GET /api/v1/catalog/items/top/?days=30
  perms: any staff member who can read the menu (same as GET /catalog/items/)
  → 200 [{ menu_item_id: UUID, quantity: decimal }]   # best first, max 24
```
Closed bills' lines of the last `days` (1–90, default 30, shop timezone, ending today) in the
request branch (`X-Branch-Id`, else the whole shop), summed per menu item (all sizes), inactive /
deleted items left out. A fixed number of queries.
- `days=1` = today; `days=30` = today and the 29 days before, from midnight shop time. Not a
  whole number from 1 to 90 → 400 `validation_error`, message and `details.days`
  "days must be a whole number from 1 to 90". Empty `days=` = 30.
- Branch: only an explicit `X-Branch-Id` (or `X-Branch-Code`) header narrows it; without one
  the whole shop counts (the middleware's default-branch fallback is not used here).
- Counts `Invoice.status = closed` by `closed_at`; open and void bills never. Items that are
  removed (`is_active` false) are left out; "not available right now" items stay.
- `quantity` is the summed line quantity as a string with 3 places ("7.000"). Ties keep the
  menu order (`sort_order`, name).
- One query (`billing.selectors.top_sold_menu_items`) whatever the item count.
- **Shop switch** `Tenant.pos_top_sellers` (default **on**, superadmin only, 2026-10-30; asked:
  the client's cashiers had to tap All or search for every item outside the list). Off → this
  endpoint answers `200 []` (no sales query), so every screen and app has fewer than 4 top sellers: no
  ★ Top sellers chip, Counter and the ticket open on **All**, search keeps menu order. A screen
  already open picks it up on its next list load (page open, or after `TOP_FRESH_MS` = 5 min).

```
GET | PATCH /api/v1/ops/tenants/<id>/pos-screen/        perms: IsPlatformSuperuser
  PATCH body: { pos_top_sellers: bool }
  → 200 { pos_top_sellers }
  errors: 400 validation_error (details.pos_top_sellers: not a JSON boolean, or not in the
          body) · 404 not_found · 400 forbidden (platform shop)
```
Audited `tenant.settings.update` on the shop (`{ before, after, changed }`, actor = the
superadmin; a save that changes nothing writes no row). The shop doesn't see or change it. UI:
Superadmin → shop → **POS screen** tab → **Top sellers on POS** (Show / Hide) and **Save**.

## Printing when a bill is paid (2026-10-24)

Shop setting `Tenant.paid_bill_print: "always" | "skip_after_pre_bill" | "on_request"` — default
**"always"** (`db_default`). **Superadmin only** since 2026-10-29 (asked: "give these options to
superadmin only"; the shop doesn't see it):

```
GET | PATCH /api/v1/ops/tenants/<id>/bill-printing/      perms: IsPlatformSuperuser
  PATCH body: { paid_bill_print: "always" | "skip_after_pre_bill" | "on_request" }
  → 200 { paid_bill_print }
  errors: 400 validation_error (details.paid_bill_print: any other value, or no
          paid_bill_print in the body) · 404 not_found · 400 forbidden (platform shop)
```

Audited `tenant.settings.update` on the shop (`{ before, after, changed }`, actor = the
superadmin; a save that changes nothing writes no row). Any staff `PATCH /tenant/settings/` that
sends `paid_bill_print` → 403 `managed_by_support` "Bill printing is set by MeelMate support.",
nothing saved; `GET /tenant/settings/` no longer returns it (`GET /tenant/me/` still does,
read-only). Not behind the `hardware.print` switch: superadmin can set it with Printers off.
UI: Superadmin → shop → **Printers** → **Bill printing** (below Copies per print), three choices
and **Save**. Admin → Printer no longer has the panel (it was there 2026-10-25 → 10-29, moved from
Shop profile). Three choices:

- **"always"** — "Print every time a bill is paid" (as before): closing a bill prints it.
- **"skip_after_pre_bill"** — "Don't print again if the guest has the pre-bill": closing skips
  the BILL job when the bill's pre-bill has the **same total** (below). Asked 2026-10-24 (Mazak):
  "print bill, then no print on cash".
- **"on_request"** — "Print only when asked": closing **never** sends the bill to the printer, with
  or without a pre-bill (counters where most guests don't take a slip). Asked 2026-10-24: a direct
  Cash still printed with the second-print switch off. **Print bill · pay later** and
  **Print pre-bill** still print (the cashier asked for them).

Payment, drawer kick, fiscal number, stock and audits never change. A skipped bill's ORIGINAL is
still unissued, so the first print on request is the ORIGINAL (receipt.md). Bill printing off
(`print_bill_on_close` false) → nothing prints whatever the setting.

Replaces the boolean `print_bill_after_pre_bill` of earlier the same day (true → "always", false →
"skip_after_pre_bill", data migration). The column stays in the DB, unused, until a later cleanup;
it is gone from the API.

**Pre-bill marker** on the bill: `Invoice.pre_bill_printed_at: datetime | null` and
`Invoice.pre_bill_total: decimal | null`, set together (the latest printed pre-bill wins), only
while the bill is **open**, when:
- the **print app says a pre-bill printed** (2026-10-29): `POST /print-jobs/<id>/ack/`
  `status: "printed"` on a pre-bill job (`printjobs.services.mark_pre_bill_from_job`), with the
  total **the slip showed** (payload `total`). Queueing a pre-bill (quick sale `bill`, checkout
  `bill`, quick-add / quick-remove `print_pre_bill`, `POST …/print/` below) never marks the bill:
  a slip that fails or times out (no app took it, printer off) leaves the bill "not printed" —
  or, for a reprint, keeps the earlier slip's marker (the guest still holds that one). A slip
  claimed and then unanswered ("No reply from print agent …") does not mark either. A repeat
  `printed` ack changes nothing; a bill closed or voided meanwhile is left alone;
- `POST /billing/invoices/<id>/receipt/print/` is called on an open bill (browser pre-bill: the
  ticket's **Print pre-bill**, Quick bill **View** — the receipt page calls it before
  `window.print()` for open bills too; offline it still prints). The browser can't confirm the
  paper, so this one marks at once.

So `skip_after_pre_bill` skips the tax invoice only when the guest really got a pre-bill: a
pre-bill that never printed → paying prints the bill.

**Slip on its way** (pending / printing pre-bill job of the bill, `printjobs.services.
pre_bill_on_its_way`): counts as printed for `POST …/discard/` (manager PIN, as a printed bill),
so leaving the table never drops a bill the guest is about to hold.

**Pay-later bill** (`Invoice.pay_later: bool`, read-only, 2026-10-29): set by quick sale `bill`
only (never `pay`, and never a bill made later on the ticket). Counts as printed for
`POST …/discard/` (manager PIN) whether or not its slip printed. Migration
`billing.0013_invoice_pay_later` marks the open bills quick sale `bill` made before it (its order is
`is_quick_bill` with the same `client_uuid`).

**Close** (`billing.services.close_invoice`, so `…/close/`, `…/settle/` and quick sale `pay`)
skips the BILL job per the setting. **Responses:** `POST …/close/`, `POST …/settle/` **and quick
sale `pay`** carry `meta.bill_print_skipped: bool` (true only when the setting skipped the print in
this call and bill printing is on; an already-closed bill → false; an `Idempotency-Key` repeat
returns the stored first answer). Quick sale sends it on every answer: `meta { replayed,
bill_print_skipped }`, false for `bill` / `hold` and for a `client_uuid` replay. `Invoice` and `UnpaidBill` add read-only `pre_bill_printed_at`;
`pre_bill_total` is stored only.

### Print on request — `POST /api/v1/billing/invoices/<id>/print/`

Sends the bill to the shop's **bill printer** (print agent), for shops that print through the
print app (the browser receipt page stays for shops without one). Body `{}`. Same rights as
`…/receipt/print/` (any role that can read bills). Another shop's bill → 404. Optional
`Idempotency-Key` (a repeat returns the stored answer, same `print_job_id`).

- `print_bill_on_close` false, or no Bills printer for the bill's branch (managed routing: the
  Bills station has no print app), or — without the printer map — the shop has no print app
  that prints (none set up, or all "prints nothing") → 409 `no_bill_printer` "No printer prints
  bills here — use Print / Save PDF on the bill page." A job is never queued that no app would
  take.
- **Open** bill → pre-bill job (`enqueue_pre_bill_if_enabled`) →
  `200 { kind: "pre_bill", print_job_id }`. The marker follows when the app says it printed.
- **Closed** bill whose original is not issued yet → the ORIGINAL BILL job (`enqueue_bill_if_enabled`;
  the agent job counts as issued, receipt.md) → `200 { kind: "original", print_job_id }`.
- Closed bill whose original was already issued → 409 `already_printed` "This bill was already
  printed — use Reprint (prints DUPLICATE)." (reprints keep their PIN rule, `…/reprint/`).
  Here "issued" is receipt.md's rule **plus** an original BILL job still queued (`pending`, not
  timed out — the print app is about to print it, e.g. the job an "always" close just queued).
  Pending jobs past the shop's print timeout are failed first (`expire_stale_print_jobs`), so a
  slip no app took never blocks the next Print. The browser claim (`…/receipt/print/`) keeps
  receipt.md's rule: it may still claim the original while that job is pending and demotes the
  job to DUPLICATE (exactly one original either way).
- Void bill → 409 `invoice_void` (`conflict_response`, `details.invoice_status`). Checked first,
  then `no_bill_printer`, then `already_printed`.
- The original claim runs under the invoice row lock, so two taps never issue two originals.

**POS.**
- Quick bill Last bill strip: when `meta.bill_print_skipped` (settle **or** pay), its **Print** sends
  the bill to the printer (`POST …/print/`); on 409 `no_bill_printer` it opens the receipt page
  (browser print), on `already_printed` it opens the receipt page (Reprint). The same Print on a
  normal paid bill (already printed) opens the receipt page as before.
- The strip is **one thin line** (2026-10-30, user's pick, so the next bill gets the height):
  "✓ Paid ₹500.00 Cash · Token 11   Return ₹50.00 [Print] [✕]" (Print / ✕ 36 px, 44 px on
  touch). The bill number and "No slip printed — tap Print if the guest wants the bill" moved to
  its tooltip and screen-reader text; it wraps only when the words don't fit (offline text,
  narrow phone). The **first item of the next bill hides it** (not during Edit items); a printed
  pay-later bill then leaves the panel as with Esc and stays in Unpaid bills. Open orders' paid
  note uses the same thin line.
- Quick bill printed-bill panel **Reprint**: `POST …/print/` (pre-bill to the printer); on
  `no_bill_printer` it opens the receipt page.
- Ticket: unchanged (it opens the receipt page after close).

## Add items to a printed bill (2026-10-24)

Asked 2026-10-24 (Mazak): after **Print bill** the guest asks for more (or the cashier missed an
item). The new items go on the **same** bill; the kitchen gets only the new items.

```
POST /api/v1/orders/<order_id>/quick-add/
  perms: Cap.ORDERS_WRITE + billing rights (billing_permissions → 403 bill_forbidden)
  headers: Idempotency-Key (the POS sends one per attempt; a replay returns the stored response)
  body: {
    lines: [ … ]               # 1–100, same shape and checks as quick-sale `lines`
    print_pre_bill?: bool = true   # false when the cashier takes the payment right away
  }
  → 200 { order: Order, invoice: Invoice }   # invoice = the same open bill, recalculated
  errors: 400 validation_error · 400 item_unavailable · 404 not_found (order / item / variant
          of another shop) · 400 order_error / billing_error (stock …) · 403 bill_forbidden ·
          409 bill_not_open (no open bill on the order: paid, discarded or void) ·
          409 split_bill (the order's lines sit on 2+ open bills — add on the ticket)
```

Error bodies (checked in this order: order 404 → body 400 → billing rights 403 → in the
transaction: item / variant 404, then the 409s, then per-line checks):
- `bill_not_open`: "This order has no open bill: it was paid, discarded or cancelled. Start a
  new bill for the extra items." `details { order_status, invoice_status }` (`invoice_status`
  = the order's linked bill: `closed` after payment, `null` after a discard).
- `split_bill`: "This order's items are on N open bills. Add the items on the ticket."
  `details { invoice_ids: [UUID] }`.
- No `client_uuid`: a retry without the same `Idempotency-Key` adds the items again.

One transaction (any error saves nothing):
1. Lock the order's open bills, then the order (same order as the parcel switch, so it can't
   deadlock with close / discard). The order must not be billed, cancelled or merged, and
   exactly one **open** bill holds its lines (`order.invoice` or a line's bill, status open).
   Else 409 as above.
2. Add each line with the same checks as `POST /orders/<id>/lines/` (availability, modifiers,
   stock). Order lines have no `taken_by`: the order's and the bill's `taken_by` stay as they
   are (staff-sales.md); the acting staff is the audit row's actor.
3. **Kitchen**: when the shop uses a kitchen (`kitchen_in_use`), fire only the new lines
   (`send_to_kitchen(line_ids=…)`; other pending lines stay pending) → an **ADD-ON** KOT with
   only these lines (orders.md / print-jobs.md KOT rules).
4. Put the new lines on the open bill: `add_invoice_line` at the order line's snapshot price,
   modifiers, `order_line_id`; packing follows the bill's `packing_applied`. Recalculate.
5. `print_pre_bill` → `enqueue_pre_bill_if_enabled` with the **new** total; the pre-bill marker
   (§ Printing when a bill is paid) follows when the app prints it. `false` → nothing prints,
   and the old marker no longer matches the total, so paying prints the tax invoice.
6. Audit `invoice.add_items` `{ order_id, line_ids, total_before, total_after }`.

Removing an item: **− Remove items** (§ Remove items from a printed bill). Anything else
(move, change an option): **Fix on ticket** opens `/pos/ticket/<order_id>` (discard the unpaid
bill there — a manager PIN when it was printed, unless the shop unticked it (manager-approval.md)
— fix the items, bill and print again). Leaving the ticket with a printed bill keeps it open.

**POS (until 2026-10-30; now § Edit items on a printed bill).** **+ Add items** on the printed-bill panel and in the Unpaid bills pay sheet.
- Add mode: an "Adding to Token N" band with **Cancel** (Esc). The slip shows the bill's lines
  (`GET /billing/invoices/<id>/`, read-only, dimmed) and below them the new items (− qty +), with
  the new total worked out on the device. Menu taps add to the new items.
- Tiles: **Print updated bill** (F4) → `quick-add` → the printed-bill panel with the new total.
  **Cash** (F8) / **UPI** (F9) / Card → `quick-add` with `print_pre_bill: false`, then
  `POST …/settle/` with `expected_due` = the returned `amount_due`.
- Online only (it changes a bill on the server); offline → "Needs a connection".

## Discount and split pay (2026-10-25)

Asked 2026-10-25: a counter sale should never need the ticket for a bill discount or a part-cash,
part-UPI payment. Design: `docs/v2/design/quick-bill-discount-split.html` (steps 1–4; the business
bill, steps 5–6, comes later).

### API

`POST /orders/quick-sale/` gains two optional fields:

```
discount?: {                  # actions "pay" and "bill" only (400 with "hold")
  type: "percent" | "fixed",
  value: decimal,             # > 0; percent ≤ 100; fixed is capped at the items (discounts.md)
  reason: string,             # required, 1–255 after trimming
}
payments?: [                  # action "pay" only, instead of `payment` (never both)
  { method: "cash" | "upi" | "card", amount?: decimal, reference?: string },
]                             # 2–3 parts, each method once; every part but the LAST has
                              # amount > 0; the last has no amount: it takes the rest
```

- **`discount`** needs `client_uuid` (400 otherwise): the approval is bound to it. It is the bill
  discount of discounts.md (on Σ line nets, before GST; packing is never discounted), set on the
  new bill before the total check, so `expected_total` is the **discounted** total.
  - Approval: the same rule as `POST …/pricing/` (`Approval.DISCOUNT`; owners / managers approve
    themselves). The token is bound to `object_id` = the sale's `client_uuid`
    (`object_type` "QuickSale"), `amount` = `value`, `amount_unit` `percent` / `money`.
    Missing or wrong → **403 `manager_approval_required`**, nothing saved.
  - Order inside the transaction: bill → discount → `expected_total` check (409
    `total_changed`) → approval consumed → audit `invoice.pricing` (with `approved_discount`) →
    pre-bill or pay + close. A 409 leaves the token unused, so "tap again" needs no new PIN.
- **`payments`** (split pay): after the total check, the parts are paid in order with
  `amount` as sent and the last part = due − the others. The rest must be > 0, else
  **400 `billing_error`** "The first part already covers the bill — pay with one method."
  Payment keys `qs:<client_uuid>:<method>`; each part is audited `invoice.payment`; a cash part
  opens the drawer. Then the bill closes as usual. An offline replay (no `expected_total`) keeps
  the typed parts and puts any price change on the last part, like a one-method replay pays
  whatever is due.

`POST /billing/invoices/<id>/settle/` takes the same `payments` list instead of `method`
(exactly one of the two, 400 otherwise). Rest = what is still due; `expected_due` is checked
first as before. Keys `settle:<invoice id>:<method>`.

Errors added: 400 `validation_error` (discount with `hold`, discount without `client_uuid` or
reason, percent > 100, value ≤ 0, `payments` with 1 or 4+ parts / a repeated method / an amount
on the last part / none on another, `payments` with `payment` or with `bill` / `hold`), 400
`billing_error` (nothing left for the last part), 403 `manager_approval_required`.

### POS

The row under the three tiles (`quick-actions`), per mode:

| Mode | Row |
|---|---|
| New bill | Card · **Split pay** (F7) · Cash given… · **Discount** (F6) · **More ▾** |
| Printed bill | Card · **Split pay** · Cash given… · New bill (Esc) |
| Adding items | Card · **Split pay** · Cash given… · Cancel (Esc) |

- **More ▾** holds **Open as ticket** (was a button of its own). With a discount set, Open as
  ticket asks first: the discount is not carried over (add it on the ticket).
- **Discount** sheet: **% off** / **₹ off**, quick values (5 / 10 / 15 / 20 %; ₹10 / 20 / 50 /
  100 under the bill), the ticket's reasons (`DISCOUNT_REASONS`) + typed (≥ 3 chars), and
  "−₹78.00 · New total ₹737.10" before applying. **Apply**: an owner / manager just applies it;
  anyone else gets the PIN pad there and then (`promptManagerApproval`, bound as above). The
  token is kept with the discount and sent with the sale; when it has expired (120 s) or the
  cart changed after a request was sent, the server's 403 opens the PIN pad again and the sale
  retries once (`withManagerApproval`). **Remove** clears it. Online only: offline the sheet
  says "Needs a connection" and a sale with a discount is never queued.
- With a discount the button reads **Discount 10%** (or **Discount ₹50**) and turns orange;
  the slip shows **Subtotal** and **Discount 10% · reason −₹78.00** above GST; Cash / UPI show
  the discounted total, worked out on the device (`estimateQuickTotal` with `discount`: the
  amount on Σ line subtotals, allocated to lines like `tax_engine.allocate`, GST per line after).
- The discount clears with the cart (sale done, Clear, last item removed). It is kept on a
  printed bill (Print bill · pay later) and shows on that slip.
- **Split pay** sheet: total; **Cash** amount typed (chips: half to the rupee, then ₹100 / 200 / 500 /
  1000 below the total); the **rest** goes on **UPI** (a switch makes it **Card**); **Pay
  ₹737.10 · Cash 500.00 + UPI 237.10**. Cash must be > 0 and below the total. New bill →
  quick-sale `payments`; printed bill / a bill from Unpaid bills (on the panel since 2026-10-30) /
  adding items → `…/settle/` `payments`. Works offline like one-method pay (queued). The Last bill
  strip says "Paid · ₹737.10 Cash 500.00 + UPI 237.10".

## Open tickets and the name menu (2026-10-25)

> The **Open tickets ▾** drop-down below was replaced the same day by the **Open orders N**
> button and the `/pos/open` screen (§ Open orders screen). Its counting rule lives on in
> `lib/pos/openTickets.ts`; the name menu is unchanged.

Asked 2026-10-25 (design `docs/v2/design/open-tickets-button.html`, option A): in a shop
without tables the always-on **Open tickets** link led to a list that is empty most of the day.

**Open tickets ▾** (only when `tables.floor` is known to be off; unknown → the **Floor** link as
before). Same look and behaviour as Unpaid, gold instead of orange (`OpenTicketsMenu`):
- **Hidden when the count is 0.** Count = `GET /orders/?active=1` (every 8 s while visible, like
  Unpaid) filtered on the device (`lib/pos/openTickets.ts`): status not billed / cancelled /
  merged, **no bill yet** (no `order.invoice` and no non-void line on a bill). A printed bill
  waiting for payment is in Unpaid only — nothing shows twice.
- Rows, newest first: **Token 14 · Counter** (token, then label, else the order number) · item
  count (non-void lines) · age and who took it. 30 min or more → late: red row, red button
  "· N late" (Unpaid's rule). Tap a row → `/pos/ticket/<id>`. Esc / a tap outside closes it.
- No server change.

**Name menu** (`StaffMenu`, every shop): the staff name in the top bar, "qbcash ▾", with a green dot
while on shift. **Clock in / Clock out** (`/shifts/me/`, `…/clock-in/`, `…/clock-out/`; the note
"Clocked in" shows above the tiles), **Admin** (owner / manager, new tab), **Account**, **Sign out**
(warns first when jobs wait in the outbox — `lib/pos/signOut.ts` + `SignOutWarning`, shared with
Floor). Needed because a counter shop reached these only through the Floor page.

The top bar (`.topbar`) is `position: relative; z-index: 30`: its blur made it a layer of its own, so
its drop-downs opened under the menu tiles. Sheets (40) still cover it.

## Remove items from a printed bill (2026-10-25)

Asked 2026-10-25: a printed bill with a mistake (wrong item, guest changed their mind) needs
items taken off as easily as **+ Add items** puts them on. The bill has no fiscal number until
it is paid (invoice-numbering.md), so changing it leaves no gap; a paid bill still needs a
credit note (credit-notes.md).

```
POST /api/v1/orders/<order_id>/quick-remove/
  perms: Cap.ORDERS_WRITE + billing rights (billing_permissions → 403 bill_forbidden)
         + Approval.REMOVE_BILL_ITEMS (non-managers; shop setting, manager-approval.md)
  headers: Idempotency-Key (the POS sends one per attempt; a replay returns the stored response)
           X-Manager-Approval (the retry after 403 manager_approval_required)
  body: {
    lines: [ { invoice_line_id: UUID, quantity: decimal } ]  # 1–100 rows, each id once;
                               # quantity = how many to take off (> 0, ≤ the bill line's qty)
    reason: string             # 3–255 after trimming
    print_pre_bill?: bool = true   # false when the cashier takes the payment right away
  }
  → 200 { order: Order, invoice: Invoice }   # invoice = the same open bill, recalculated
  errors: 400 validation_error · 404 not_found (order of another shop) · 403 bill_forbidden ·
          409 bill_not_open · 409 split_bill (as quick-add) ·
          409 bill_changed (a line is no longer on the bill, or has fewer than `quantity`) ·
          400 bill_would_be_empty · 400 line_not_linked · 400 billing_error (below what is paid) ·
          403 manager_approval_required
```

Error bodies (checked in this order: order 404 → body 400 → billing rights 403 → in the
transaction: the 409s, then per-line checks, then the approval):
- `bill_changed`: "This bill just changed. Open it again." `details { invoice_line_id }`.
- `bill_would_be_empty`: "That takes every item off the bill. To cancel the whole bill, open
  the ticket and cancel the order."
- `line_not_linked`: "This item can't be removed here. Fix it on the ticket." (a bill line
  with no order line: bills from before line-discounts.md, or added straight to the bill).
- `billing_error`: "New total X would be below the Y already paid." (part-paid bill).

One transaction (any error saves nothing, a 403 included):
1. Lock the order's open bills, then the order (as quick-add). Exactly one **open** bill holds
   its lines, else 409 `bill_not_open` / `split_bill`.
2. Each row: the bill line must be on that bill (409 `bill_changed`), linked to an order line
   (400 `line_not_linked`), with at least `quantity` (409 `bill_changed`).
   - **All of it** → the bill line is deleted; the order line becomes `void` with
     `void_reason` = reason and no bill (it counts in the day report's voids).
   - **Part of it** → both lines lose `quantity` (order line item adjustment re-sized as
     `set_line_quantity` does; the bill line is re-priced by the recalculation).
3. Recalculate the bill (bill discount, packing, GST). At least one line must stay
   (400 `bill_would_be_empty`) and the new total must not fall below what is already paid
   (400 `billing_error`). Refresh the order status from its lines.
4. **Manager approval** `remove_bill_items`, bound to `object_id` = the bill and `amount` =
   the removed item value Σ round2(quantity × unit_price) (before tax, discounts and packing:
   the POS works out the same figure). Checked last, so a 403 rolls everything back and a
   refused body never uses the token up.
5. **Kitchen**: rows the kitchen already got (`preparing` / `ready` / `served`) print one
   **CANCEL** KOT with the removed quantity (print-jobs.md; gated by `print_kot_on_send`).
   Pending rows print nothing.
6. `print_pre_bill` → updated pre-bill with the **new** total; marked once printed (as quick-add).
7. Audit `invoice.remove_items` `{ order_id, reason, lines: [{ invoice_line_id, order_line_id,
   name, quantity_before, quantity_removed, was_status }], removed_value, total_before,
   total_after, approved_by }`.

**POS (until 2026-10-30; now § Edit items on a printed bill).** **− Remove items** next to
**+ Add items** on the printed-bill panel and in the Unpaid bills pay sheet → `RemoveItemsSheet`:
- Loads the bill (`GET /billing/invoices/<id>/`). Each row: name, options, − qty + (new
  quantity, 0 … what is on the bill) and a trash button (all of it). A changed row shows
  "−1" in red; a row at 0 is struck through. Taking off every row is blocked with the
  "cancel the whole bill on the ticket" hint.
- Reason chips (`VOID_REASONS`) + text, required. New total estimated on the device
  (same method as add mode).
- **Remove · print bill** (`print_pre_bill: true`) or **Remove only**. A cashier gets the
  manager PIN pad (`withManagerApproval`, bound as above), unless the shop turned the PIN off.
- Done → the printed-bill panel shows the updated bill ("Updated" stamp when not printed);
  pay from there as usual. 409 → the sheet closes and Unpaid bills refresh.
- Online only (it changes a bill on the server); offline → "Needs a connection".

## Edit items on a printed bill (2026-10-30)

Asked 2026-10-30: one **Edit items** button instead of **+ Add items** and **− Remove items**,
one screen that adds and takes off (a whole item too), and the manager PIN typed on that
screen. The two endpoints above stay (older POS builds); the POS now sends everything through
one call, so a bill is never half changed.

```
POST /api/v1/orders/<order_id>/quick-edit/   # 200 meta.pre_bill_job_id (§ Pre-bill slip), null when not printed
  perms: Cap.ORDERS_WRITE + billing rights (billing_permissions → 403 bill_forbidden)
         + Approval.REMOVE_BILL_ITEMS when `remove` has rows (non-managers, shop PIN switch on)
  headers: Idempotency-Key (one per attempt; a replay returns the stored response)
           X-Manager-Approval (token bound to the bill + removed item value, as quick-remove)
  body: {
    add?: [ … ]                # 0–100 rows, same shape and checks as quick-sale `lines`
    remove?: [ { invoice_line_id: UUID, quantity: decimal } ]   # 0–100, as quick-remove
    reason?: string            # 3–255 after trimming; required when `remove` has rows
    print_pre_bill?: bool = true
  }
  At least one row in `add` or `remove`, else 400 validation_error "Add or take off at least
  one item." A missing / short reason with `remove` rows → 400 validation_error `details.reason`.
  → 200 { order: Order, invoice: Invoice }   # the same open bill, recalculated
  errors: everything quick-add and quick-remove return (same codes, same messages).
```

One transaction (any error saves nothing, a 403 included):
1. `add` rows → exactly quick-add steps 1–4 (ADD-ON KOT for the new rows, on the same bill).
2. `remove` rows → exactly quick-remove steps 1–5 (CANCEL KOT for fired rows, approval
   checked last). New rows count as staying: swapping every old item for new ones is allowed;
   `bill_would_be_empty` only when nothing would stay.
3. `print_pre_bill` → **one** updated pre-bill with the final total.
4. Audit: `invoice.add_items` and/or `invoice.remove_items` with their usual payloads (the
   add row's `total_after` is the total before the removals).

**POS** (`/pos/counter`, replaces the two buttons and `RemoveItemsSheet`; the ticket since
2026-10-30, below):
- **Edit items** on the printed bill (its own button, or a tap anywhere on the bill; a bill picked
  from Unpaid bills is on the panel the same way since 2026-10-30) → edit mode: the slip's top
  line says **Editing** with **Cancel** (Esc, back to the bill as it was);
  More → Fix on ticket; menu taps add new rows.
- The slip lists the bill's rows, each with − qty + (0 … what is on the bill) and a bin
  (all of it; ↺ puts it back). A lowered row shows "−1", a removed one is struck through.
  New rows follow under "+ New items" with − qty + as before.
- When something comes off: **Reason** chips (`VOID_REASONS`) + text, and — for a cashier
  or waiter when the shop's PIN switch is on — a **Manager PIN** box (4–6 digits, hidden).
  Taking off every row with nothing new → the "cancel the whole bill on the ticket" note.
- Tiles: **Print bill** (updated · F4) → `quick-edit` with `print_pre_bill: true`.
  **Cash** / **UPI** / Card / Split → `quick-edit` with `print_pre_bill: false`, then settle
  with the returned `amount_due`. **Save only** → `quick-edit`, nothing prints.
- The PIN is checked first (`POST /auth/manager-approval/`); a wrong PIN clears the box with
  "Wrong PIN. Try again." and nothing is saved.
- Online only; 409 `bill_not_open` / `split_bill` / `bill_changed` → edit mode closes and
  Unpaid bills refresh.

### No band, tap the bill, and the ticket too (2026-10-30)

Asked 2026-10-30 (owner, testing Print bill → add / remove): "if I click the print bill screen it
should also turn to edit", "currently old design is showing in that card", and "instead of Token
waiting make it short so the bill gets more height". Picked: **tap the bill = edit**, **a menu tap
on a printed ticket adds to the same bill**, **no band**.

- **No band** above a printed bill or Edit items, on Counter and the ticket: the token, order type
  and time are on the slip's meta row, the print state on the stamp, so the band only took rows
  away (at 1366 × 768 it was 83 px of the 609 px panel; about 5 rows showed). The screen-reader
  heading stays (`sr-only`). The slip's top line in Edit items: **✎ Editing · menu adds · −
  takes off** + **Cancel** (Esc).
- **Tap the bill**: a printed bill carries an **Edit items** button (top right, keyboard: Tab +
  Enter) and a tap anywhere on it opens Edit items (not on a button inside it, not after
  selecting text). A menu tap on Counter still starts the next guest's bill.
- **The ticket** (`/pos/ticket/<id>`, table or Counter / takeaway token) gets the same Edit items
  (shared `lib/pos/billEdit.ts`, `BillEditFields`), through the same `quick-edit` call — it has no
  Counter-only check — when the order has one open bill, nothing is paid on it, it is not
  complimentary, the order still runs and the role can bill:
  - The printed bill looks like Counter's: rows on it drop "In kitchen · On bill"; totals are
    Subtotal (only with a discount / service / complimentary), Packing, **GST** (one row),
    Round off, **Total**; Paid / Due only once something is paid (`BillSummary compact`). The
    "Bill open · printed · due ₹X" band is gone (the customer's name / GSTIN moved to the header
    line, which is now one line with the full text as a tooltip).
  - Its **Edit items** button, a tap on the bill or on a row on it, or **a menu tap** (sizes /
    options: the sheet first) opens Edit items — the dish goes on the same bill, not on a second
    bill later (before, it joined the order unbilled while Cash still took the old total).
    Rows not on the bill (e.g. added from the waiter app) keep their own controls.
  - Edit items there: Counter's editing slip (`QuickReceipt`), reason chips + Manager PIN, tiles
    **Print bill** (updated · F4) · **Cash** (F8) · **UPI** (F9), then **Card · Cash given… ·
    Save only**; Send to kitchen, Split pay, Discount and More wait until it is saved or
    cancelled. New rows go to the kitchen as an ADD-ON KOT (`quick-add`). Esc / Cancel drops the
    change; opening another ticket from the strip drops it too.
  - **Save only** on the ticket stamps the bill **UPDATED · NOT PAID** (as on Counter) until it is
    printed again (the server keeps `pre_bill_printed_at` from the old slip).
  - A Counter token's ticket now says **EAT HERE** like Counter (it said TAKEAWAY for every order
    without a table; `table_label` "Counter" = eat here).

## Open orders screen (2026-10-25)

Asked 2026-10-25: one screen with every open order, its items and its total, and bill
buttons on each, so the counter bills an order without opening its ticket first. Choices:
the same buttons as Quick bill (**Cash / UPI / Card** = paid and closed, **Print bill** = pay
later → Unpaid bills), for **all shops** (counter shops and table shops).

### API

```
GET /api/v1/orders/open/
  perms: Cap.ORDERS_READ (like GET /orders/)
  query: branch from X-Branch-Id like the rest of the POS
  → 200 [OpenOrder], meta: { count, limit: 100 }

OpenOrder = Order (OrderSerializer, the same fields as GET /orders/<id>/) + {
  bill_preview: {
    subtotal, packing_charge_amount, service_charge_amount, tax_amount,
    round_off, total: decimal,
    line_discount_amount, no_charge_amount: decimal,   # added 2026-10-25 (backend), below
    currency_code: string,
  } | null
}
```

Money fields are 2-place strings like `Invoice` ("67.00", "-0.30") with the same meaning as the
bill's fields of the same name: `subtotal` is gross (Σ qty × price); `line_discount_amount` =
item discounts (percent / fixed), `no_charge_amount` = complimentary lines (line-discounts.md),
so exclusive-tax shops reconcile as subtotal − line_discount_amount − no_charge_amount +
packing + service + tax + round_off = total (tax-inclusive shops: tax is inside the prices).

- Which orders: the open orders of this branch with **no bill yet** — status not billed /
  cancelled / merged, no `order.invoice`, no non-void line on a bill (the rule of
  `lib/pos/openTickets.ts`; a printed bill waiting for payment is in Unpaid bills, never
  here). Tables and takeaways alike. Newest first, max 100.
- `bill_preview` = the bill `POST /orders/<id>/bill/` (all lines) would make right now: the
  order lines' snapshot prices and modifiers, item discounts, parcel packing, the shop's
  default service charge when a new bill gets one, GST per line and the rupee round-off. It
  comes from the same code as the real bill (a shared pricing function; no invoice row is
  written). `null` when nothing is billable (no non-void lines).
  - Built (2026-10-25): `orders.open_orders.bill_previews` makes the unsaved bill and lines
    with the builders `create_invoice_from_order` saves (`orders.services.order_bill_fields` /
    `order_line_bill_fields` → `billing.services.new_invoice` / `new_invoice_line`) and prices
    them with `billing.legal.price_invoice` → `billing.pricing.price_bill`, the pure function
    every real recalculation (`recalculate_invoice` → `legal.apply_tax`) runs. No row written,
    no lock. Service charge: none today (off by default, CCPA; a new bill starts with the
    model defaults in `new_invoice`, so a default added there shows in the preview too).
- A fixed number of queries, not one per order (`orders.selectors.open_orders_without_bill`
  prefetches lines with item, tax profile and variant; one lookup of the shop's fallback tax
  rate).
- Any staff member with `Cap.ORDERS_READ` (no billing rights needed; a waiter who can't bill
  sees the cards without buttons). Another shop's staff → 403.

```
POST /api/v1/orders/<id>/checkout/
  perms: Cap.ORDERS_WRITE + billing rights (user_can_create_bills → 403 bill_forbidden)
  headers: Idempotency-Key (the POS sends one per tap; a replay returns the stored answer)
  body: {
    action: "pay" | "bill"
    payment?: { method: "cash" | "upi" | "card", reference?: string (≤ 64) }
                              # required for "pay", refused for "bill"
    expected_total: decimal   # required: the total the card showed
  }
  → 200 { order: Order, invoice: Invoice }, meta: { bill_print_skipped: bool }
    (an Idempotency-Key replay returns the stored 200 with meta.replayed = true)
```

Checked in this order: order 404 → body 400 (`validation_error`, `details` names the field:
`action`, `payment`, `expected_total`) → billing rights 403 → in the transaction below.

Quick sale's steps 4.1–4.5 on an order that already exists, in **one transaction** (any error
saves nothing):

1. Lock the order. Closed (billed / cancelled / merged) or already has a bill (order or any
   non-void line) → **409 `already_billed`**, `details: { invoice_id | null }` (the order's
   bill, else a line's; null for a cancelled / merged order without one). Message: "This
   order already has a bill. Find it in Unpaid bills or the bill list." ("This order was
   cancelled." / "This order was merged into another ticket." for those).
2. No non-void lines → 400 `order_error` "Nothing to bill on this order".
3. Shop uses a kitchen (`kitchen_in_use`) → fire the lines not sent yet (a KOT for those only,
   like **Send to kitchen**). Lines already in the kitchen are left alone.
4. Bill every non-void line (`create_invoice_from_order`).
5. Bill total ≠ `expected_total` → **409 `total_changed`**, `details: { total, expected_total }`.
6. `bill`: pre-bill print when bill printing is on; `pre_bill_printed_at` is set when the
   print app says it printed (as quick sale). The bill stays open → Unpaid bills.
7. `pay`: pay the full due (`method`, `reference`, payment key `checkout:<invoice id>`), close
   (fiscal number, stock, bill print per `paid_bill_print`), order → `billed`. Same audits,
   drawer kick and print jobs as the separate calls. Nothing due (a 0 total) → no payment row.

Built in `orders/open_orders.py` `run_checkout`, reusing quick sale's `kitchen_in_use`,
`check_expected_total`, `print_pre_bill` and `pay_and_close` (`orders/quick_sale.py`). The
bill's `taken_by` is the order's taker (staff-sales.md); the payment's `received_by` is the
cashier. No `client_uuid` (the order already exists): repeats are safe through the order lock
(409 `already_billed`) and the Idempotency-Key.

Errors as quick sale (`validation_error`, `bill_forbidden`, `order_error`, `billing_error`,
`total_changed`, `invoice_closed` / `idempotency_conflict`) plus 404 `not_found` (order not in
this shop) and 409 `already_billed`.

### POS: `/pos/open`

- **Open orders** screen: a grid of cards, newest first, refreshed every 8 s while visible.
  Card: title (`openTicketTitle`: "Token 14 · Counter", "T4", …), age and who took it (30 min
  or more → late, red), the items ("2 × Chicken biryani", modifiers in small text, void
  lines left out), the total (`bill_preview.total`, shop currency), then **Cash · UPI · Card**
  and **Print bill (pay later)**. Tap the card's title or items → `/pos/ticket/<id>` (add
  items, discount, split).
- Card behaves like Quick bill's Card button. Each tap sends a fresh Idempotency-Key; the
  card is busy until the answer comes back.
- Done → the card leaves the list and a note says what happened ("Token 14 paid · ₹410 cash",
  "Bill printed — it's in Unpaid bills"). 409 `total_changed` → the card shows the new total
  and "Total changed — tap again". 409 `already_billed` → the list refreshes with a note.
- A role that can't bill (`roleCanBill` false) sees the cards without bill buttons. No bill
  preview (nothing to bill) → "No items", no buttons. Offline → buttons off, "Reconnect to
  bill" (never queued: the total has to be the server's).
- Entry: **Open orders N** in Quick bill's top bar (every shop; it replaces the counter shop's
  **Open tickets ▾** drop-down) and in the Floor's top bar. Hidden when N is 0; "· N late" in
  red like before. Back → the page it came from. (2026-10-28: now the **Open orders** tab of the
  one top bar, on every screen — § Top bar and bill strip.)

Built 2026-10-25 (web), details:
- **Button** (`OpenOrdersButton`, removed 2026-10-28 for the top bar's tab): a link to `/pos/open?from=counter|floor`, gold like the old
  drop-down, red with "· N late". N is counted on the device from `GET /orders/?active=1`
  (`openOrdersCount` in `lib/pos/openTickets.ts`, the same rule as the endpoint): Floor uses the
  orders it already polls; Quick bill polls it every 8 s in every shop (billing roles). The
  heavier `GET /orders/open/` (bill previews) is called only by the screen.
- **Back**: `?from=counter` → Quick bill, `?from=floor` → Floor; opened without `from` → the
  device's POS home (`posHomePath`). The ticket's own Back is unchanged (Quick bill / Floor).
- **Card** (`OpenOrderCard`): the title is the link to the ticket, stretched over the items, so
  title and items are one tap target and one tab stop. Item rows: void lines left out, the same
  dish with the same options on two lines shown once ("1 × Tea" + "2 × Tea" → "3 × Tea"); more
  than 8 rows → 7 rows + "+ N more". Buttons: **Cash · UPI · Card** in a row, **Print bill (pay
  later)** under them; the tapped one reads "Saving…" / "Printing…" and the card's buttons are
  off until the answer. Card sends no reference (like Quick bill's Card).
- **Notes** above the cards: "Token 14 paid · ₹410.00 cash" (with **Print** when
  `meta.bill_print_skipped`, else a link to the receipt), "Token 14: bill printed — it's in
  Unpaid bills" (**Show bill**), "Token 14 was already billed — list updated. Check Unpaid
  bills." (409 `already_billed`), "… is no longer open in this shop — list updated." (404).
  Other errors stay on the card with the server message and its `Ref`.
- A refresh that started before a bill went out is dropped (it would bring the card back);
  the screen refreshes again at once. A non-billing role sees a one-line hint instead of buttons.
  Offline with no list yet → "You're offline"; a failed refresh keeps the last list with "Can't
  reach MeelMate — showing the last list".

## Top bar and bill strip (2026-10-28)

Asked 2026-10-28 (design B of the canvas https://claude.ai/artifact/Bk51LxgcdCqHRSV4qowhoL, with
small photo tiles): "some menu click, header gone — I want the header always", and Floor + Quick
bill on one screen. Cause: every POS page drew its own `<header className="topbar">` with its own
buttons (Bills and Day had only "Back to floor"), and the bar scrolled away with the page.

**Top bar** (`components/pos/PosTopBar.tsx`, every POS screen: Billing, ticket, Floor, Open
orders, Bills, Day, Account, merged ticket):
- Shop name (`/tenant/settings/` `name`, else the slug) and a second line the page sets ("Table
  T4", "Bills"); then the tabs **Billing** (`/pos/counter`, roles that bill) · **Floor**
  (`tables.floor`) · **Open orders N · M late** (always; count as before, hidden at 0) ·
  **Bills** · **Day** (owner / manager / cashier and the plan module). The tab of the screen is lit;
  a ticket counts as Billing for roles that bill, else Floor.
- Then the page's own controls (Unpaid bills on Billing; branch picker, New takeaway, Refresh on
  Floor; Refresh on Open orders), the printer pill, Full screen (icon), Shortcuts (?) where the page
  has a list, and the name menu (Clock in / out, Admin, Account, Sign out — they left the Floor's
  bar). Name-menu notes show in the bar when the page doesn't show them.
- Pinned (`position: sticky`) from 861 px; phones keep it in the flow and the tabs scroll sideways.
- Shop facts come from `lib/pos/posFrame.ts` (`/tenant/me/` + `/tenant/settings/`, once per
  sign-in, 5 min, last answer kept on the device for offline reloads).

**Bill strip** (`components/pos/BillStrip.tsx`, under the bar on Billing and the ticket):
**Counter** (Quick bill) · **+ Takeaway** · the open takeaways (`#21`, else the order number) ·
every table · **All tables** (→ Floor). Tap: Counter → Quick bill; a takeaway or busy table → its
ticket; a free table → `POST /orders/ {table_id}` (queued offline like the Floor) → its ticket;
reserved → Floor (bookings live there); blocked → off. + Takeaway on Billing switches the cart to
Takeaway; elsewhere it opens Billing in Takeaway (roles that can't bill get a takeaway ticket, like
the Floor). The chip of the bill on the right is ringed. Chips show **what the order still owes
and its age** ("₹724", "25m", **LATE** at 30 min) — `GET /orders/totals/`, § Bill preview and table
totals (2026-10-28 second slice); no totals yet or an older API → the item count ("3 items"), as in
the first slice. Hidden in a shop without tables and with no open takeaway.

**One poll** (`lib/pos/liveFloor.ts`): `GET /orders/?active=1` (+ `GET /tables/floor/` and
`GET /orders/totals/` while a strip is shown) every 8 s while visible, shared by the bar and the strip and kept across pages; the Floor
hands over the lists it loads itself. Quick bill no longer polls the open count on its own.

**Leaving an open bill** (ticket, 2026-10-29): Back, a tab, a strip chip or the name menu's Account
**never asks** (the old Leave bill open / Discard & leave sheet is gone). `lib/pos/leaveBill.ts`
`discardsOnLeave`: a **draft** bill — open, online, no payment, not printed, not a counter
**pay-later** bill (`pay_later`, 2026-10-29: Print bill · pay later with the printer offline left
an unprinted bill, and opening its ticket then leaving dropped it out of Unpaid), no bill discount /
service charge / customer details / whole-bill NC, and holding every item of the ticket — is
discarded on the way out (`POST /billing/invoices/<id>/discard/`, no keypad; the tap waits for it,
then goes through). Its items are unbilled again, so the next Cash / UPI / Print bill makes the same
total; an open bill has no number yet, so there is no gap. Every other open bill (part-paid, printed,
something typed on it, a seat / picked-items bill while other items wait, offline) stays open and
the tap goes straight through, and so does a bill whose pre-bill slip is still **sending**. A
refused discard (printed on another device meanwhile, a slip on its way, offline) also just
leaves the bill open. Discard on purpose stays in **More → Discard bill**.

**Leaving an empty bill** (ticket, 2026-10-29): a ticket with **no items** — opened from
+ Takeaway (a role that can't bill) or a free table and left with nothing added, or every item
removed — is not kept as an open order. `lib/pos/leaveBill.ts` `dropsOnLeave` (still active, no
bill on the order or its lines, no non-void line), online, with nothing for it still queued
offline: the tap waits for `POST /api/v1/orders/<id>/drop-empty/` (no body, `orders.write`,
`Idempotency-Key` optional; `orders/empty_orders.py`), then goes through.

- **Never used** — status still `open`, no line ever sent (`sent_at`), no print job for the order,
  no tables joined, nothing merged into it: the order and its (void) lines are **removed**, not
  cancelled, so staff sales and the day close count no cancel. The table is free again
  (`release_table_if_idle`). Its token goes back on the roll when it is still the newest of today's
  business date (takeaway-tokens.md § Given back). Audit `order.drop_empty` `{number, table_label,
  token_number, token_returned, removed_lines}`.
- **Used** — something reached the kitchen or a printer, then every item was voided: a real cancel
  (`cancel_order`, reason "No items left", audit `order.cancel`). No keypad: each void already
  had its own approval and CANCEL KOT. The token is not given back.
- `200 { result: "removed" | "cancelled", token_returned }`; `404 not_found` (other shop too);
  `409 not_empty` (a dish was added meanwhile, e.g. on another device; the order row is locked, so
  a concurrent add waits and then fails, or this call sees it), `409 order_closed`, `409 has_bill`.
  Any refusal, an error or offline just leaves the ticket open.

**Empty orders never show** (safety net for a closed browser, a power cut, or old ones): a
takeaway with no items is left out of the strip (unless it is the bill on the right) and the
Floor's takeaway list (`floorView.splitActiveOrders`); a table whose order has no items looks free
on the strip, but a tap opens that order (no second one). `openTickets.orderHasItems` keeps them
out of the **Open orders N** count and its late count; the server's `orders.selectors.with_items`
keeps them out of `GET /orders/open/`, the day close's `open_orders_count` and the day report's
`open_orders`.

**Tiles** (Billing photo cards and the ticket's menu): photo left (3.1 rem), name and price right,
about 30 dishes on a 1366 × 768 screen instead of 12. Prices drop ".00" (`compactPriceText`); a
range already says "sizes", so only **OPTIONS** is tagged (it wraps under the price when narrow).
The badge for a dish in the bill and its ring are chili now.

**Same menu on Billing and the ticket**: the ticket dropped its left category rail for Quick bill's
category chips above the dishes, uses the same tile grid (`.quick-grid`), the same rows when most
dishes have no photo (`prefersMenuList`, grouped under All), and the same bill column width. A tap
on Counter or a table in the strip changes only the bill on the right; the menu stays in place.
Since 2026-10-29 the ticket also has the **★ Top sellers** chip (opens on it like Quick bill;
`lib/pos/topSellers.ts`), Quick bill's search (short code, first letters), the top bar's
**Unpaid** button and **Cash given…** (display only: chips + "Return ₹X", also on the paid bill),
and the full screen width (`.main--ticket` was capped at 1440 px, so a wide counter screen showed
the ticket centred between dark margins).

**Switching screens** (2026-10-29): Counter and a ticket used to ask for the whole menu again on
every strip tap (items, categories, `/tenant/settings/`, kitchen notes, top sellers), and the ticket
loaded in three steps one after another (order + menu → its bill → a 200 ms wait + the bill
preview). Now:
- `lib/pos/menuStore.ts` keeps the last menu per sign-in and branch; a screen starts with it (no
  "Loading menu…") and asks again only when it is older than 60 s — on the ticket after the order
  is up, so it never slows the order. Two screens asking at once share one round of calls.
- Top sellers are kept 5 min; the Unpaid list is kept between screens.
- The ticket asks for the order, its open bill (or, with none, the bill preview) at the same time,
  using what the strip's last poll knows about the order (`liveFloor.knownOpenOrder`); a wrong guess
  is just asked again.

## Table bill panel (2026-10-28)

Asked 2026-10-28 (owner, screenshots of bigdaycafe): design B was not matched — the table bill on
the right was still the old panel (tick boxes, Send kitchen, Bill selected, Bill all unbilled,
Move / merge, Cancel ticket), and Billing still had a Floor tab. Picked: **full match**, **Floor tab
hidden for billing staff**, **money on the chips**.

**Top bar.** Roles that bill see **Billing · Open orders · Bills · Day**; the Floor (bookings,
Mine / All) opens from the strip's **All tables** and counts as Billing. Waiters (no billing) keep
**Floor · Open orders**. The receipt screen (`/pos/receipt/<id>`) now has the bar too (not printed).

**The panel** (`/pos/ticket/<id>`, right column, the same width as Quick bill's bill):
- Header: **Table T4** (takeaway: its label) with **LATE · 25M** (or the age), then
  "4 seats · Waiter: Arun · In kitchen · ORD-0091"; Token, Parcel and **Move** on the right.
- ~~**Bill open** bar~~ (gone 2026-10-30, § Edit items on a printed bill: the stamp and the tiles
  say it; the customer's name / GSTIN is on the header line). **No charge (whole bill)** and
  **Customer / GST details** live in **More ▾** (2026-10-29: most shops rarely use them; there is no plan module
  for them, and a GST-registered shop must still be able to give a business customer a GSTIN
  bill, so they stay one tap away rather than switchable off).
- The slip (Quick bill's look, `TicketReceipt`): shop name, "TABLE T4 · EAT HERE / PARCEL ·
  ORD-0091", one row per line — name, options, kitchen note, item discount, kitchen status
  (**New · not sent** in chili, In kitchen, Ready, Served, Void), seat, On bill — × qty, rate and
  amount under an Item · Qty · Rate · Amount heading (2026-10-31, § Bill panel columns).
  A tap on a row opens its controls under it (− qty +, kitchen note, discount / complimentary,
  void: the ticket's own rules and sheets). Totals before a bill: `GET /orders/<id>/bill-preview/`
  (Subtotal, item discounts, complimentary, service, packing, GST / GST (included), round off,
  Total), asked again when the unbilled lines change; offline / older API → "Items ₹X / Total
  ₹X + GST". With a bill open: its own summary — since 2026-10-30 Counter's short one (GST,
  Total; § Edit items on a printed bill) — and payments; a paid bill keeps CGST / SGST. On a desktop the
  whole slip scrolls as one, items first.
- **Send to kitchen · N new** (F2), full width, when new lines wait.
- **Print bill** (pay later · F4) · **Cash** (F8) · **UPI** (F9), each with the amount (the open
  bill's due, else the preview's total). Phones: Cash / UPI move to the dock, as on Quick bill.
- **Card · Split pay** (F7) **· Discount** (F6) **· More ▾**.

**What one tap does** (the same calls as before — `POST /orders/<id>/send-kitchen/`,
`POST /orders/<id>/bill/`, payments, close — so offline still queues them):
- **Cash / UPI / Card**: new lines go to the kitchen first (when the shop has a kitchen), then the
  open bill — or a new bill for every unbilled item — is paid in full and closed. The screen
  **stays on the table** (2026-10-29, owner: "no need to show the print screen"): the slip gets a
  green **PAID · CASH** stamp, the foot "Paid ₹53 · Bill 2627-0077 · CASH" with **Print again**
  (F4). Closing already sends the bill to the bill printer (the shop's `paid_bill_print`), as on
  Quick bill. A bill paid in full by Split pay shows **Paid in full · Close bill** (F8) first.
- **Next bill from a paid Counter / Takeaway ticket** (2026-10-30, Mazak: "when paid cash I
  cannot quickly take order"): a paid ticket's menu used to fade (nothing can join a closed
  bill), so the next customer needed a tap on the strip's Counter first. Now, when the paid
  order has **no table** (Counter / Takeaway) and the role can bill, the menu stays live: a tap
  on an item (or Enter in search) opens `/pos/counter?add=<menu item id>` and Quick bill starts
  the next bill with it (sizes / options open its sheet there). **New bill** (Esc, also the
  phone dock) next to More ▾ opens Quick bill empty. The paid bill, PAID stamp and **Print
  again** stay until then. A paid **table** keeps the faded menu: a waiter's tap must never
  start a Counter bill by mistake.
- **Print bill**: the same bill, then `POST /billing/invoices/<id>/print/` to the bill printer
  (pre-bill); the slip gets Quick bill's red **PRINTED · NOT PAID** stamp and the tile says
  **Reprint**. Never a print screen: no bill printer → a message (set one in Admin → Printer, or
  More → Print from this device). Pay later with Cash / UPI. Offline: the bill opens (estimate)
  and prints once synced.
- **Print again** (paid bill): `…/print/` (the ORIGINAL, when the shop did not print it at
  close), else `POST /billing/invoices/<id>/reprint/` — a DUPLICATE, manager PIN for staff
  (`reprint` approval), sent to the bill printer like Bills → Reprint, without the screen.
- **Split pay** / **Discount**: open the bill first if needed, then a sheet over the screen —
  Split pay: method, amount, UPI ref, **Add part** (payments listed); Discount: the bill's discount
  / service charge box. **Done** closes the sheet.
- **More ▾**: Bill some items (tick boxes on the billable rows, then **Bill selected (n)**, F4),
  Bill seat A…, Open bill (no print), Print from this device (bill open or paid), No charge (whole
  bill) and Customer / GST details (bill open), Discard bill (bill open, nothing paid), Move /
  merge, Cancel ticket.
- **Messages** (2026-10-29) are pop-up notes over the menu, bottom-left (above the dock on
  phones), so they never push the bill down: a note fades after 6 s, an error stays until ✕, the
  KOT print chip fades 4 s after every KOT of the send printed (a failure stays with Retry). At
  1366 × 768 the slip went from about 1½ items to 5–6 visible without scrolling.
- A waiter who can't bill sees "Waiters cannot create bills in this shop…" instead of the pay
  buttons; Send to kitchen, line controls, Move and Cancel stay.

**Red "printed, not paid" chip** (2026-10-29): a strip chip whose order has an open bill the guest
already holds (`bill_printed` in `GET /orders/totals/`) turns chili red with a **PRINTED** tag in
place of the age / LATE.

**Keys** (`POS_SHORTCUT_HELP`): F2 send, F4 print bill (Bill selected while ticking; Print again
on a paid bill), F8 cash
(close when paid in full), F9 UPI, F6 discount, F7 split pay, Esc New bill (a paid Counter /
Takeaway ticket). F9 is New takeaway on the Floor only.

## Out of this slice

- Item short codes, favourites / top sellers first, Malayalam names (audit §2.1, §4)
- Business bill (buyer GSTIN, name and address) on the quick screen (use **More → Open as
  ticket**; design steps 5–6)
- Item discount / complimentary on the quick screen (next design; use **Open as ticket**)
- Server-side feature gating of the endpoint (BRAIN §5 "Module switches")

## Bill preview and table totals (2026-10-28)

Asked 2026-10-28 for the ticket redesign (the table bill looks like Quick bill): before the bill
is opened the ticket shows **Subtotal / GST / Total**, and the bill strip shows money per table
("₹724 · 25m"). Until now the only priced preview was `GET /orders/open/`, which prices every
open no-bill order of the branch. Two small read-only endpoints, priced by the same code
(`orders.open_orders.bill_previews` → `billing.legal.price_invoice`); nothing is written or locked.

### API

```
GET /api/v1/orders/<id>/bill-preview/
  perms: Cap.ORDERS_READ (like GET /orders/<id>/; no billing rights needed)
  → 200 { data: BillPreview | null }
  → 404 not_found (unknown id, or another shop's order)

BillPreview = the `bill_preview` object of GET /orders/open/: {
  subtotal, line_discount_amount, no_charge_amount, packing_charge_amount,
  service_charge_amount, tax_amount, round_off, total: decimal (2-place strings),
  currency_code: string,
}
```

- `data` = the bill `POST /orders/<id>/bill/` (all lines) would make **now**: the order's
  **unbilled** non-void lines only (no `invoice`). Works on a split / partly billed order (the
  lines already on a bill are left out) and on an order whose bill is open and waiting for
  payment (only lines added after it count).
- `null` when nothing is unbilled (no lines, only void lines, every line on a bill) or the order
  is closed (billed / cancelled / merged).
- Scoped like `GET /orders/<id>/`: the shop (tenant) of the request; the branch header is not a
  filter (an order opened by its id is found whichever branch the device has selected).
- Queries: order + lines (with item, tax profile, variant) + the shop's fallback tax rate.

Example:

```json
{ "data": { "subtotal": "61.00", "line_discount_amount": "0.00", "no_charge_amount": "0.00",
            "packing_charge_amount": "0.00", "service_charge_amount": "0.00",
            "tax_amount": "6.30", "round_off": "-0.30", "total": "67.00",
            "currency_code": "INR" },
  "meta": { "request_id": "…" } }
```

```
GET /api/v1/orders/totals/
  perms: Cap.ORDERS_READ (waiters too)
  query: branch from X-Branch-Id like the rest of the POS
  → 200 [OrderTotals], meta: { count, limit: 100 }

OrderTotals = {
  order_id: uuid,
  unbilled_total: decimal,   # BillPreview.total of the unbilled non-void lines; "0.00" when none
  bill_due: decimal,         # Σ amount_due of the order's OPEN bills; "0.00" when none
  bill_printed: boolean,     # an OPEN bill of the order was printed for the guest (pre-bill
                             # marker set) — the strip's red "Printed" chip (2026-10-29)
  currency_code: string,     # the shop's currency (the bill's when there is a preview)
}
```

- Which orders: every **active** order of the request branch (status open / in kitchen / ready /
  served — the set of `GET /orders/?active=1`), newest first, at most 100 (`OPEN_ORDERS_CAP`).
  Orders with nothing to pay are listed too, with "0.00" / "0.00".
- `unbilled_total`: priced exactly like `bill-preview` (and `GET /orders/open/`).
- `bill_due`: the order's open bills are its own `invoice` and the bills its lines are on (split
  bills: several) — the rule of `orders.services._open_invoice_ids`. Each counts its
  `amount_due` (total − payments, never below 0, `billing.services.invoice_amount_due`). Closed
  and void bills count 0.
- Money still to come from the table = `unbilled_total + bill_due`.
- `bill_printed` (2026-10-29): true when one of those open bills has `pre_bill_printed_at` (the
  guest holds a printed bill, not paid yet); false when none is printed or there is no open bill.
  Read in the same query as the dues.
- A fixed number of queries whatever the number of orders: orders + lines (item, tax profile,
  variant) + fallback tax rate + open bills + their payments.

Example: T7 just sat down (no items yet); T4 has a printed bill of 412.00, part-paid 100.00,
and one puff added after it (30.00):

```json
{ "data": [
    { "order_id": "a91d…", "unbilled_total": "0.00", "bill_due": "0.00", "currency_code": "INR" },
    { "order_id": "6f0c…", "unbilled_total": "30.00", "bill_due": "312.00", "currency_code": "INR" }
  ],
  "meta": { "count": 2, "limit": 100, "request_id": "…" } }
```

### Built (2026-10-28, backend)

- `orders/selectors.py`: `order_for_bill_preview(tenant, id)` and
  `active_orders_for_totals(tenant, branch=…)` load orders with branch + taken_by and lines with
  `menu_item__tax_profile` + `variant` (what `bill_previews` reads).
- `orders/open_orders.py`: `order_bill_preview` (null for a closed order, else `bill_previews`
  for that one order) and `order_totals` (previews + `billing.selectors.open_invoice_dues`).
- `billing/selectors.py`: `open_invoice_dues(tenant, invoice_ids)` → `{invoice_id: amount_due}`
  for the open bills among the ids (two queries; none without ids).
- Serializers: `BillPreviewSerializer` (shared with `GET /orders/open/`), `OrderTotalsSerializer`.
- Routes: `totals/` next to `open/` (before `<uuid:order_id>/`), `<uuid:order_id>/bill-preview/`.
- No model change, no migration.

### Web use

- Ticket (`/pos/ticket/<id>`): the bill column's **Subtotal / GST / Total** before the bill is
  opened come from `bill-preview` (refetched after each line change); once a bill is open the
  bill's own numbers show as before.
- Bill strip: each table / takeaway chip shows `unbilled_total + bill_due` with its age
  ("₹724 · 25m", shop currency from `currency_code`), from one `GET /orders/totals/` per poll next
  to `GET /orders/?active=1`. This replaces the 2026-10-28 rule "chips show item count and age,
  not money" (§ Top bar and bill strip).
