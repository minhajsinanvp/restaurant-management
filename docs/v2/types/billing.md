# Billing types — MeelMate ERP V2

POS / guest bill domain. Depends on Catalog (+ Inventory deduct on close).

Feature key: `billing.pos`

**Payment note (this slice):** record **cash / UPI / card** only. UPI = staff marks received (manual). No Razorpay/PhonePe auto-capture for guest bills yet.

## Invoice

```
InvoiceStatus = "open" | "closed" | "void"

Invoice {
  id: UUID
  tenant_id: UUID
  number: string              # FY series: "2627-0001" (see below)
  status: InvoiceStatus
  client_uuid: UUID | null    # offline idempotency key (sync)
  currency_code: string
  subtotal: Decimal           # Σ line qty × unit_price (gross, before item adjustments)
  line_discount_amount: Decimal   # Σ percent/fixed item discounts (line-discounts.md)
  no_charge_amount: Decimal       # Σ complimentary (nc) lines (line-discounts.md)
  is_no_charge: bool              # API only: total 0 and every line nc
  discount_type / discount_value / discount_amount / discount_reason   # bill discount, on Σ line nets
  service_charge_type / service_charge_value / service_charge_amount
  packing_applied: bool           # packing-charge.md: order.is_parcel AND shop switch, set on create
  packing_charge_amount: Decimal  # Σ line packing_amount (inside taxable value)
  prices_include_tax: bool        # shop switch `prices_include_tax` when the bill is made; GST is backed out of prices (§ Tax maths 6b)
  tax_amount: Decimal         # Σ line GST (CGST+SGST+IGST)
  round_off: Decimal          # grand total − exact total (signed, INR only)
  total: Decimal              # taxable + tax + round_off (rupee-rounded grand total)
  document_type: "tax_invoice" | "bill_of_supply"   # bill_of_supply when the shop is composition or unregistered (Tenant.NO_TAX_REGIMES)
  buyer_name / buyer_gstin / buyer_address / buyer_phone: string   # B2B (optional)
  place_of_supply_state: string   # GST state code; blank = outlet (supplier) state; explicit override only when the service is performed in another state; frozen at close
  supplier_snapshot: object   # resolve_supplier() frozen at close (shop-profile.md)
  reprint_count: int
  pre_bill_printed_at: datetime | null   # latest pre-bill of this bill, set only while open (quick-bill.md § Printing when a bill is paid)
  pay_later: bool                        # made by the counter's Print bill · pay later: discard needs the PIN, printed or not (quick-bill.md)
  notes: string
  closed_at: datetime | null
  taken_by: StaffRef | null   # whose sale (staff-sales.md): the order's taker, or the signed-in user on a direct bill
  created_at / updated_at
}
```

See `docs/v2/types/discounts.md` for pricing math + `POST .../pricing/`.

## Invoice number (FY series)

See **invoice-numbering.md**. In short:
- An open bill's `number` is the provisional `OPEN-<12 hex>`.
- The fiscal number (`2627-0001`, `BS2627-0001` for a bill of supply, `KOCH-2627-0001` for a branch with its own GSTIN) is assigned at **close** from a gapless, row-locked counter.
- Discarded bills never take a number.
- `series` and `financial_year` are filled at close.

## InvoiceLine

```
InvoiceLine {
  id: UUID
  tenant_id: UUID
  invoice_id: UUID
  menu_item_id: UUID
  variant_id: UUID | null
  name_snapshot: string       # frozen name at sale time
  quantity: Decimal
  unit_price: Decimal         # order-billed lines: the order line's snapshot unit_price (incl.
                              # modifiers); direct POST lines/: variant.price or item.base_price
  modifiers: Array<{ option_id, group_id, group_name, name, price }>  # copied from the order line
                              # (modifiers.md); [] when none; immutable once closed
  tax_rate: Decimal           # percent, e.g. 5.00 for 5% GST
  line_subtotal: Decimal      # qty * unit_price
  discount_type / discount_value / discount_reason / discount_amount   # item adjustment copied
                              # from the order line (line-discounts.md); "none" by default
  order_line: UUID | null     # order line it was billed from (null for direct lines/)
  packing_unit_charge: Decimal  # MenuItem.packing_charge snapshot when billed (packing-charge.md)
  packing_amount: Decimal     # qty × packing_unit_charge when the bill has packing_applied and the
                              # line isn't nc; else 0
  hsn_sac_code: string        # from MenuItem.hsn_sac_code (default 996331), set on add / at close
  taxable_value: Decimal      # line_subtotal − item adjustment − discount share + service-charge share
                              # + packing_amount
  cgst_rate / sgst_rate / igst_rate: Decimal
  cgst_amount / sgst_amount / igst_amount: Decimal
  line_tax: Decimal           # cgst + sgst + igst (or single VAT for non-INR)
  line_total: Decimal         # taxable_value + line_tax
}
```

Tax model (India): rate from **TaxProfile** slabs (`docs/v2/types/tax-profile.md`). Line stores resolved `tax_rate` snapshot. Combined % for calc; receipt may split CGST/SGST halves.

## Tax maths (GST) — `apps/billing/tax_engine.py`, `apps/billing/legal.py`

All `Decimal`, `ROUND_HALF_UP`, 2 dp. Run on every recalculation (add line, pricing, buyer, pay, close).
1. `line_subtotal = qty × unit_price`; `subtotal = Σ line_subtotal`. Item adjustment (line-discounts.md): `net = line_subtotal − line discount_amount` (percent / fixed capped at the line / nc = whole line).
2. `discount_amount` (percent of Σ nets or fixed, capped at Σ nets). It is allocated to lines in proportion to their `net`. With no item adjustments `net = line_subtotal` (unchanged maths).
3. `service_charge_amount` (percent of the post-discount amount, or fixed). It is allocated in proportion to each line's post-discount value and taxed at that line's own rate.
4. Allocations are exact to the paisa: remainder paise go to the largest fractional share, then the largest line, then by position.
5. `taxable_value = net − discount share + service share + packing_amount` (an nc line: 0, no GST). Packing (packing-charge.md) is outside the discount and service-charge bases and taxed at the line's rate; bills without `packing_applied` compute exactly as before.
6. Tax per line:
   - **Intra-state:** `CGST = SGST = round(taxable × rate/2 %)`.
   - **Inter-state:** used when the place of supply (explicit override only — never the buyer GSTIN) differs from the supplier state. `IGST = round(taxable × rate %)`.
   - **Non-INR shop:** one tax = `round(taxable × rate %)`, with no GST split and no round-off.
   - **Composition / unregistered:** all tax is 0, and `document_type = bill_of_supply`.
6b. **Prices include tax** (`invoice.prices_include_tax`, copied from the shop switch when the bill is made; tax-profile.md § Tax-inclusive prices). Every money input — item price, item discount, bill discount (fixed), service charge (fixed), packing — is tax-inclusive. Steps 1–5 run unchanged and give the line's **gross** `g = net − discount share + service share + packing`; GST is then backed out of it:
   - **Intra-state:** `CGST = SGST = round(g × (rate/2) / (100 + rate))`, `taxable = g − CGST − SGST`.
   - **Inter-state:** `IGST = round(g × rate / (100 + rate))`, `taxable = g − IGST`. **Non-INR:** the same with the single tax.
   - **Composition / unregistered** (or rate 0): `taxable = g`, no tax.
   - So `taxable + tax = g` exactly per line, and a ₹105 item at 5% bills ₹100.00 + 2.50 + 2.50 = ₹105.00. `subtotal` is then the tax-inclusive gross. Percent discounts / service charges give the same totals as the exclusive maths on the ex-tax price (within a paisa per line).
7. Invoice `tax_amount` is the sum of the line amounts, so the per-rate summary reconciles exactly.
8. `round_off = round(taxable + tax, ₹1) − (taxable + tax)`, and `total` = the rounded value.
9. Line rate resolution order (tax-profile.md): explicit `tax_rate` → item TaxProfile → 18% for a `specified_premises` shop → tenant default profile → 5%.

**Service charge (CCPA 2022):**
- Off by default (`service_charge_type = none`).
- When on, it is labelled "Service charge (voluntary)". `InvoiceSerializer.service_charge_applied` / `service_charge_label` and the receipt's `service_charge.applied` expose this.
- Removing it (`service_charge_type: "none"`) is always allowed and needs no PIN.

**At close:**
- `supplier_snapshot` and `place_of_supply_state` are frozen.
- Blank line `hsn_sac_code` values are filled.
- After that, the receipt uses only the snapshot.

## Buyer details (B2B)

`POST /api/v1/billing/invoices/<id>/buyer/`. Needs `Cap.BILLING_WRITE` and is an open bill only.
- Body (all optional, blank clears): `{ buyer_name, buyer_gstin, buyer_address, buyer_phone, place_of_supply_state }`.
- `buyer_gstin` is validated: format, state and check digit.
- **Place of supply = the outlet (IGST Act §12(4)).** Restaurant/food service is supplied where it is performed, so the buyer's GSTIN state never changes the place of supply — a Karnataka GSTIN on a Kerala bill still pays CGST + SGST.
- `place_of_supply_state` is an explicit override only for service **performed in another state** (e.g. outdoor catering). Only then does the bill switch to IGST. Sending it blank clears the override (back to the outlet's state). Sending only `buyer_gstin` leaves it unchanged.
- Tax is recalculated.
- Errors:
  - 400 `validation_error` with `details {field: message}`.
  - 400 `billing_error` if the new total falls below the amount already paid.
  - 404 for another shop's bill.
- Returns the Invoice.

The Invoice API also returns `round_off, document_type, igst_amount, buyer_*, place_of_supply_state, reprint_count`, and per line `hsn_sac_code, taxable_value, cgst/sgst/igst rate+amount`.

## Payment

```
PaymentMethod = "cash" | "upi" | "card"

Payment {
  id: UUID
  tenant_id: UUID
  invoice_id: UUID
  method: PaymentMethod
  amount: Decimal
  reference: string           # UPI ref / last4 — optional
  recorded_at: datetime
  received_by: StaffRef | null   # who took the money (staff-sales.md); a replayed key keeps the original
}
```

## Split pay

One open invoice can take **many** payments until paid.

```
amount_paid = sum(payments.amount)
amount_due  = max(0, invoice.total − amount_paid)
```

Rules:

- `POST .../payments/` — amount must be `> 0` and `≤ amount_due`
- `POST .../close/` — refuses if `amount_due > 0`
- Invoice API includes `amount_paid`, `amount_due`, `payments[]`

POS: bill creates invoice → add cash/UPI/card chunks → close when due is 0  
(shortcut: pay remaining + close in one tap).

## Locking, idempotency, immutability (Phase 1)

- `record_payment`, `close_invoice` and `discard_open_invoice` re-read the invoice with `select_for_update` and re-check status and amount due **inside the lock**. That means no overpay, no double close, and stock is deducted exactly once.
- **Payment idempotency:**
  - Send `idempotency_key` (≤64 chars) in the body or the `Idempotency-Key` header. The POS sends one uuid per payment attempt and reuses it on retry and in the offline outbox.
  - A repeat returns the original payment: 200, with `meta.replayed=true` and `meta.payment_id`. No new row is created and no audit entry is added. This works even after the bill is closed.
  - Reusing a key on another bill returns **409 `idempotency_conflict`**.
  - Every payment response now carries `meta {payment_id, replayed}`.
- **Closed bills are immutable.** `lines/`, `pricing/`, `buyer/`, `payments/` (new key) and `discard/` on a non-open bill return **409**:
  - `invoice_closed` for a closed bill. The message points to a credit note.
  - `invoice_void` for a void bill.
  - The response carries `details.invoice_status`.
- **Close is idempotent.** Closing an already-closed bill returns 200 and does nothing, so offline replays are safe. Closing a void bill returns 409 `invoice_void`.
- **Discard** needs `Cap.BILLING_WRITE`, plus a manager PIN (`Approval.DISCARD_INVOICE`) when the bill was printed — the guest has it — unless the shop unticked it (manager-approval.md). Fiscal numbers are assigned at close, so voiding an OPEN unpaid bill never leaves a gap in the series. An optional `{reason}` can be sent. Always audited as `invoice.discard` (actor, reason, provisional number, total).

## Bill history

`GET /api/v1/billing/invoices/?status=&from=&to=&q=&branch=&limit=&offset=` needs `Cap.BILL_HISTORY` (owner, manager, cashier).
- `status`: one status or a comma-separated list.
- `from` / `to`: `YYYY-MM-DD` in the shop timezone, applied to `closed_at`, or to `created_at` for bills that aren't closed.
- `q`: matches the number or the buyer's name, phone or GSTIN.
- `branch`: a branch id.
- `taken_by`: a staff id, `me` or `none` (not recorded) — see **staff-sales.md**. A bad value → 400 `validation_error`.
- Results are newest first.
- `limit` defaults to 50 (max 200).
- `data` is still a list. Paging info is in `meta {count, limit, offset, next_offset}`.
- `method`: `cash` | `upi` | `card` (2026-10-24) — bills with at least one payment by that method
  (a split bill shows under each of its methods; never twice in one list). Blank = no filter.
  Anything else (case matters) → 400 `validation_error` "method must be cash, upi or card",
  `details: { method: "method must be cash, upi or card" }`.
- `totals=1` (or `true`; 2026-10-24) adds `meta.totals` for **every** bill matching the filters
  (all pages, not just this one): `{ count: int, total: decimal, paid: { cash, upi, card, other }:
  decimal }`, money as 2-place strings ("0.00" when none) — `count` = `meta.count`; `total` = Σ
  bill totals (open and void bills too unless `status` says otherwise); `paid` = Σ payment
  amounts by method on those bills (`other` = any other method; with `method` set, the other
  methods of split bills still show). Credit notes are not netted here (reports do that). Two
  extra queries whatever the bill count. Without `totals`, `meta` is unchanged.

**UI** (`components/bills/BillHistory.tsx`, POS `/pos/bills` and Admin bills). The date filter is one
**Dates** button (`components/DateRangePicker.tsx`, `lib/dateRange.ts`; 2026-10-24, replaced the
From / To browser date boxes): quick ranges **All dates · Today · Yesterday · This week · Last
week · Last 7 days · This month · Last month · Last 30 days** apply at once; **custom** = tap the
first day, then the last, in a two-month calendar (one month as a bottom sheet on phones), then
Apply. Weeks start on Monday, days are the device's calendar, future days can't be picked. The
button shows the preset's name, else the dates ("12–16 Oct 2026"). Default stays **All dates**.

Also on the list (2026-10-24): **search as you type** (300 ms after the last key; Enter / Search
still search at once); **Paid by** chips **Any · Cash · UPI · Card** (`method`); a **totals bar**
above the rows for the current filters (`totals=1`): "42 bills · ₹18,450.00 · Cash ₹9,200.00 · UPI
₹9,250.00" (a method with ₹0 is left out; offline / older API → no bar; with status **All** it adds
"includes open and void bills", since `totals` follows the status filter).

## Reprint

`POST /api/v1/billing/invoices/<id>/reprint/` needs `Cap.BILLING_WRITE` plus `Approval.REPRINT` (owners and managers are auto-approved).
- Closed bills only. Otherwise 409 `invoice_not_closed`.
- `reprint_count += 1`, so the receipt shows `is_duplicate` and prints "DUPLICATE".
- Audited as `invoice.reprint`.
- Enqueues a bill print job when `print_bill_on_close` is on.
- Returns the receipt payload, with `meta {print_job_id, reprint_count}`.

Refunds and corrections go through credit notes. See **credit-notes.md**.

## API (this slice)

- `POST /api/v1/billing/invoices/` — create open invoice (+ optional lines)
- `GET  /api/v1/billing/invoices/` — list
- `GET  /api/v1/billing/invoices/<id>/`
- `POST /api/v1/billing/invoices/<id>/lines/` — add line
- `POST /api/v1/billing/invoices/<id>/payments/` — record payment
- `POST /api/v1/billing/invoices/<id>/pricing/` — discount + service charge (open only)
- `POST /api/v1/billing/invoices/<id>/close/` — close, deduct stock via recipes; `meta.bill_print_skipped: bool` (quick-bill.md § Printing when a bill is paid)
- `POST /api/v1/billing/invoices/<id>/buyer/` — B2B buyer details + place of supply (open only)
- `GET  /api/v1/billing/invoices/<id>/receipt/` — GST receipt payload (receipt.md)
- `POST /api/v1/billing/invoices/<id>/discard/` — void unpaid open bill
- `POST /api/v1/billing/invoices/<id>/no-charge/` — whole bill complimentary (line-discounts.md)
- `GET  /api/v1/billing/invoices/unpaid/` — open bills of the request branch, oldest first (quick-bill.md)
- `POST /api/v1/billing/invoices/<id>/settle/` — pay what is due + close, atomic (quick-bill.md)

## Close behaviour

1. Recalc totals from lines  
2. Status → `closed`, set `closed_at`  
3. For each line → `inventory.deduct_for_menu_sale` (qty)  
4. Insufficient stock → 400 (manager reconciles; offline sync can flag later)  
5. BILL print job when `print_bill_on_close`, unless the shop's `paid_bill_print` skips it (`on_request`, or `skip_after_pre_bill` with the bill's `pre_bill_total` equal to its total) (quick-bill.md § Printing when a bill is paid)

## Out of this slice

- Online payment gateway, tip/overpay, FY start-month tenant setting UI, KOT/orders link, print agent binary
- Equal-split without assigning lines (see `split-bill.md` for seat/item split)
