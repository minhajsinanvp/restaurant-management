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
  pre_bill_printed_at: datetime | null   # § Second print after a pre-bill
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
Tables (`tables.floor`) is off and the role can bill; otherwise Floor. Floor's top bar has
**Quick bill**; Quick bill has **Floor**. The last choice is kept per device
(`localStorage meelmate.pos.home` = `counter` | `floor`). A role that can't bill is sent to Floor.

**Layout.** Category chips with full names · search · menu | cart, full screen width. The
menu has two looks, the same rule for every shop (2026-10-24, option B of
`docs/v2/design/quick-bill-no-photo-tiles.html`):
- **Menu list** when fewer than half of the shop's items have a photo
  (`lib/pos/quickBill.ts` `prefersMenuList`): rows with name left, price right (".00" dropped,
  a **SIZES** tag for 2+ sizes, **OPTIONS** for a required choice), qty in the bill at the row
  start; in columns of ≥ 17 rem (3 at most). **All** with no search groups the rows under the
  category names, in chip order ("Other" last); a category or a search shows only the rows.
- **Photo cards** otherwise: near-square tiles that grow with the screen, photo on top.
- Phones (≤ 600 px) always get rows (no photos). The cart is a sticky dock with the total and
  the Cash / UPI buttons.

**Adding.**
- Tap a tile → +1 in the cart at once. The same item + size + options merges into one row.
- The add-item sheet opens only when the item has 2+ sizes or a required option group.
- Long-press (½ s) or right-click a tile → the sheet (qty, size, options, kitchen note).
- Search: Enter adds the first match and clears the search, so `/ tea Enter / vada Enter F8`
  works from the keyboard.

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
**Unpaid bills**. Online, the panel then shows **that bill as printed**: a "Token N · waiting for
payment" band, the slip (from the cart as sold) dimmed under a **PRINTED · NOT PAID** stamp, and
the tiles become **Reprint** (receipt page) · **Cash** (F8) · **UPI** (F9), with **Card** and
**Cash given…** below. Cash / UPI / Card there settle this bill (`POST …/settle/`, `expected_due`
= its total). **New bill · keep unpaid** (Esc), or tapping any menu item, starts the next bill;
the printed one stays in Unpaid bills. Offline the bill has no id yet, so the panel keeps the
plain "Saved offline" strip.

**Unpaid bills**: a **top-bar button** "Unpaid N · ₹total ▾" (orange; hidden when none; 2026-10-24,
it was a row above the menu and bill and cost them ~90 px of height) that opens the list
(`GET /billing/invoices/unpaid/`, every 8 s
while visible) with label · token · amount due · age, newest first (the customer at the counter
most likely got their bill a moment ago; day close still lists every open bill). Tap one → pay sheet with Cash / UPI / Card
and cash given → `POST …/settle/` → the tax invoice prints (unless § Second print after a
pre-bill skips it). **View** opens the receipt page (browser print of the pre-bill).

**Open as ticket**: `action: "hold"`, then opens `/pos/ticket/<id>`.

**Offline.** When the online attempt fails with a network error the sale is queued as one
outbox job (`order.quick_sale`, same `client_uuid`, **without** `expected_total` so a replay
can't be refused for a price change). The strip says "Saved offline — bill number and print
after sync". The job counts as a money job in the queue (offline.md).

**409 `total_changed`** → the shown total becomes `details.total`, with "Total is now ₹X —
tap again".

## Second print after a pre-bill (2026-10-24)

Shop setting `Tenant.print_bill_after_pre_bill: bool` — default **true** (`db_default` true);
`GET` / `PATCH /tenant/settings/` (owner/manager, `Cap.SHOP_SETTINGS_WRITE`), audited
`tenant.settings.update` like the other switches. Admin → Shop profile: **Print the bill again
when paid** ("after a pre-bill").

- **true** (as before): paying a bill that had a pre-bill also prints the tax invoice (two slips).
- **false**: when the guest already has a pre-bill **for the same total**, closing the bill does
  not send the tax invoice to the printer. Payment, drawer kick, fiscal number, stock and audits
  are unchanged. The tax invoice's ORIGINAL is still unissued, so the first **Print** from the
  receipt page prints it as the original (receipt.md). Asked 2026-10-24 (Mazak): "print bill,
  then no print on cash".

**Pre-bill marker** on the bill: `Invoice.pre_bill_printed_at: datetime | null` and
`Invoice.pre_bill_total: decimal | null`, set together (the latest pre-bill wins), only while the
bill is **open**, when:
- quick sale `action: "bill"` queued a pre-bill job (`enqueue_pre_bill_if_enabled` returned a job);
- `POST /billing/invoices/<id>/receipt/print/` is called on an open bill (browser pre-bill: the
  ticket's **Print pre-bill**, Quick bill **Reprint** / **View** — the receipt page now calls it
  before `window.print()` for open bills too; offline it still prints).

**Close** (`billing.services.close_invoice`, so `…/close/`, `…/settle/` and quick sale `pay`):
skip the BILL job when `print_bill_after_pre_bill` is false **and** `pre_bill_total` equals the
bill's total at close. A bill whose total changed after its pre-bill (items, discount, service
charge) prints as usual. Bill printing off (`print_bill_on_close` false) → nothing prints, as before.

**Responses.** `POST …/close/` and `POST …/settle/` add `meta.bill_print_skipped: bool` (true
only when this rule skipped the print in this call; an already-closed bill → false; a repeat
with the same `Idempotency-Key` returns the stored first answer). `Invoice` and `UnpaidBill`
add read-only `pre_bill_printed_at`; `pre_bill_total` is stored only (not in the API).
Quick sale `pay` never skips (the bill is made and closed in the same call, no pre-bill).

**POS.** Quick bill: when `meta.bill_print_skipped`, the Last bill strip says "Not printed again —
the guest has the pre-bill" and keeps **Print**. Ticket: unchanged (it opens the receipt page
after close, where **Print** issues the original).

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
5. `print_pre_bill` → `enqueue_pre_bill_if_enabled` and the pre-bill marker
   (§ Second print after a pre-bill) with the **new** total. `false` → nothing prints, and the
   old marker no longer matches the total, so paying prints the tax invoice.
6. Audit `invoice.add_items` `{ order_id, line_ids, total_before, total_after }`.

Removing an item or fixing a mistake is **not** here: **Fix on ticket** opens
`/pos/ticket/<order_id>` (discard the unpaid bill there — no PIN, it has no number yet — fix the
items, bill and print again).

**POS.** **+ Add items** on the printed-bill panel and in the Unpaid bills pay sheet.
- Add mode: an "Adding to Token N" band with **Cancel** (Esc). The slip shows the bill's lines
  (`GET /billing/invoices/<id>/`, read-only, dimmed) and below them the new items (− qty +), with
  the new total worked out on the device. Menu taps add to the new items.
- Tiles: **Print updated bill** (F4) → `quick-add` → the printed-bill panel with the new total.
  **Cash** (F8) / **UPI** (F9) / Card → `quick-add` with `print_pre_bill: false`, then
  `POST …/settle/` with `expected_due` = the returned `amount_due`.
- Online only (it changes a bill on the server); offline → "Needs a connection".

## Out of this slice

- Item short codes, favourites / top sellers first, Malayalam names (audit §2.1, §4)
- Discounts on the quick screen (use **Open as ticket**)
- Split payment (part cash, part UPI) on the quick screen (use **Open as ticket**)
- Server-side feature gating of the endpoint (BRAIN §5 "Module switches")
