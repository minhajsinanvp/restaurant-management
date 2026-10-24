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
  → 200 Invoice (closed), meta.already_closed: bool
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

**Layout.** Category chips with full names · search · menu grid | cart. Phones: the cart is a
sticky dock with the total and the Cash / UPI buttons.

**Adding.**
- Tap a tile → +1 in the cart at once. The same item + size + options merges into one row.
- The add-item sheet opens only when the item has 2+ sizes or a required option group.
- Long-press (½ s) or right-click a tile → the sheet (qty, size, options, kitchen note).
- Search: Enter adds the first match and clears the search, so `/ tea Enter / vada Enter F8`
  works from the keyboard.

**Cart.** Rows with − qty + and remove. **Parcel** chip when the shop charges packing.
The total is worked out on the device (`lib/pos/quickBill.ts`, the counter-sale case of
`billing/tax_engine.py`: no discounts, no service charge, same state), from the menu's
`tax_rate` / `packing_charge` and the shop's `tax_regime`, `prices_include_tax`,
`packing_charge_enabled`, `currency_code` (`GET /tenant/settings/`). The server checks it
(`expected_total`).

**Paying.** **Cash ₹X** (F8) and **UPI ₹X** (F9) are big; **Card** is smaller. One tap posts
the sale (`action: "pay"`). Success → the cart clears and a **Last bill** strip shows number · token · total ·
method · change, with **Print** (receipt page) — the print agent already printed it when
bill printing is on.

**Cash given** (optional, display only): chips for the next notes above the total plus a
typed amount → "Return ₹270". The payment is always the bill total.

**Print bill · pay later** (F4): `action: "bill"`. The cart clears and the bill joins
**Unpaid bills**.

**Unpaid bills**: a strip on the counter screen (`GET /billing/invoices/unpaid/`, every 8 s
while visible) with label · token · amount due · age, newest first (the customer at the counter
most likely got their bill a moment ago; day close still lists every open bill). Tap one → pay sheet with Cash / UPI / Card
and cash given → `POST …/settle/` → the tax invoice prints. **View** opens the receipt page
(browser print of the pre-bill).

**Open as ticket**: `action: "hold"`, then opens `/pos/ticket/<id>`.

**Offline.** When the online attempt fails with a network error the sale is queued as one
outbox job (`order.quick_sale`, same `client_uuid`, **without** `expected_total` so a replay
can't be refused for a price change). The strip says "Saved offline — bill number and print
after sync". The job counts as a money job in the queue (offline.md).

**409 `total_changed`** → the shown total becomes `details.total`, with "Total is now ₹X —
tap again".

## Out of this slice

- Item short codes, favourites / top sellers first, Malayalam names (audit §2.1, §4)
- Discounts on the quick screen (use **Open as ticket**)
- Split payment (part cash, part UPI) on the quick screen (use **Open as ticket**)
- Server-side feature gating of the endpoint (BRAIN §5 "Module switches")
