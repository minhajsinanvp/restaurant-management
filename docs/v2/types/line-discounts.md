# Complimentary (NC) and item discounts — MeelMate ERP V2

Comp one dish ("kitchen error", "staff meal"), give 10 % off one item, or put a whole bill "on the
house" — with a reason, a manager PIN and an audit row. Phase 3 #1 ("Run the floor"), slice 3.

Feature key: `billing.pos`. Depends on Orders, Billing, Manager approval, Day close, Print jobs.

## Concept

- An **item adjustment** lives on the order line and travels with it (move lines, split bill,
  discard/re-bill). When the line is billed it is copied onto the invoice line; while that invoice
  is **open** every change is mirrored onto it and the bill is recalculated in the same transaction.
- Kinds: `percent` (0 < v ≤ 100), `fixed` (₹ off the **whole line**, capped at the line's value),
  `nc` (complimentary = 100 % off, shown as "Complimentary").
- The bill-level discount (`discounts.md`) still exists and applies **after** item adjustments.
- GST: discounts recorded on the invoice at the time of supply reduce the taxable value
  (CGST Act s.15(3)(a)); an NC line has taxable value 0 and no GST. Modifiers are part of the
  line, so the adjustment covers them too.
- Stock is still deducted for NC / discounted lines at invoice close (they were served).

## Fields

```
LineDiscountType = "none" | "percent" | "fixed" | "nc"

OrderLine {
  ...
  discount_type: LineDiscountType      # default "none"
  discount_value: Decimal              # percent or money; "100" for nc; 0 for none
  discount_reason: string              # required (≥ 3 chars) unless none
  discount_amount: Decimal             # computed: min(value-based amount, qty × unit_price)
}

InvoiceLine {
  ...
  discount_type, discount_value, discount_reason, discount_amount   # copied; frozen at close
  order_line: UUID | null              # the order line it was billed from (null: direct POST
                                       # lines/, or billed before this slice)
}

Invoice {
  ...
  line_discount_amount: Decimal        # Σ discount_amount of percent/fixed lines
  no_charge_amount: Decimal            # Σ discount_amount of nc lines
  is_no_charge: bool                   # API: total 0 and every line nc (receipt banner)
}
```

`discount_amount` is recomputed whenever quantity or the adjustment changes (percent follows
quantity; fixed stays the same money amount, capped). Money is `Decimal`, `ROUND_HALF_UP`, 2 dp:
percent = round(qty × unit_price × v / 100), fixed = min(v, gross), nc = gross.
Code: `apps/billing/line_discounts.py` (types, validation, amount, approval rule).

## Bill math (replaces discounts.md "Order of math" step 1–2)

1. `subtotal` = Σ line `qty × unit_price` (gross, unchanged)
2. line nets = line subtotal − line `discount_amount`
3. bill `discount_amount` from type/value on **Σ line nets** (fixed capped at Σ nets), allocated to
   lines in proportion to their nets
4. service charge on the after-discount base (unchanged); 100 % off → no base → 0
5. per line `taxable_value = net − bill-discount share + service share`, GST per line as today
6. `total = Σ taxable + Σ tax`, rounded as today

Fixed bill discounts are capped at Σ line nets (no negative bills). Existing bills with no item
adjustments compute exactly as before.

## API

### Item — `POST /api/v1/orders/lines/<id>/discount/`
```
{ discount_type: LineDiscountType, discount_value?: string, reason?: string }
```
- Line must be non-void and not on a **closed** invoice. Order must be active.
- On an open bill: the invoice line + bill are recalculated; refused when the new total would be
  below `amount_paid` ("Remove payments first").
- Validation: percent 0 < v ≤ 100; fixed > 0 (capped at the line value); nc ignores value;
  `reason` ≥ 3 chars unless `none`. 400 `validation_error` otherwise.
- **Manager approval** (owners/managers self-approve):
  - `nc` → `Approval.NO_CHARGE`, bound `object_id` = line id.
  - `percent`/`fixed` → `Approval.DISCOUNT`, bound `object_id` = line id, `amount` = value,
    `amount_unit` = `percent` / `money`.
  - Needed when turning an adjustment on, switching kind, or raising the value. Free: removing
    (`none`), lowering within the same kind, reason-only edits.
- Audit `order.line.discount` `{ order_id, invoice_id, name, quantity, before{type,value,amount},
  after{type,value,amount}, reason, approved_by }`.
- Online only in the POS (approval can't be queued). `Idempotency-Key` honoured.
- Returns the `Order` (lines carry the new fields). The client refetches the open invoice.
- Permissions: `Cap.BILLING_WRITE` (same as `pricing/`); a waiter only while
  `Tenant.waiters_can_bill` (403 `bill_forbidden`); kitchen → 403 `role_forbidden`.
- Errors: 404 `not_found` (other shop / unknown line) · 400 `validation_error` (input, void line,
  order not active, total below paid, open bill made before this slice whose line can't be matched —
  "discard and re-bill") · 409 `invoice_closed` (line on a closed bill) ·
  403 `manager_approval_required`. A request that changes nothing returns 200 with no audit row.
- Locking: open bill → invoice row, then the order, then the line (same order as close / discard,
  which lock the invoice first).

### Whole bill — `POST /api/v1/billing/invoices/<id>/no-charge/` `{ reason }`
- Open invoice with **no payments**. Sets `nc` (same reason) on every line of the bill and on
  their order lines, clears the bill discount and service charge → total 0, round-off 0.
- `Approval.NO_CHARGE` bound `object_id` = invoice id. Audit `invoice.no_charge`
  `{ number, lines, gross, reason, approved_by }`.
- Closing a ₹0 bill needs no payment. It takes the next number in the normal series (a zero-value
  tax invoice counts as a document issued in GSTR-1 Table 13).
- Undo before close: set lines back with the item endpoint (`none`), or discard the bill.
- Approval is asked every time for non-managers (also when every line is already nc); every call is
  audited. `lines` in the audit payload = `[{ name, quantity, amount }]` (gross per line).
- Errors: 400 `validation_error` (reason < 3 chars, payments present — "Remove payments first",
  empty bill) · 409 `invoice_closed` / `invoice_void` · 404 · 403 `bill_forbidden` /
  `manager_approval_required`. Returns the `Invoice`.

## Receipt, print, reports

- Receipt payload lines gain `discount: { type, value, reason, amount } | null` (`value`: percent as
  a short rate string `"10"` / `"12.5"`, fixed as money `"50.00"`, nc `"100"`); totals gain
  `line_discount_amount`, `no_charge_amount`, `is_no_charge`. Web receipt and the thermal bill print
  under the line `  Complimentary (Staff meal)   -250.00` or `  Discount 10% (Regular)   -25.00`;
  totals show "Item discounts" and "Complimentary" rows before the bill discount; `is_no_charge`
  prints a `COMPLIMENTARY - NO CHARGE` banner. Agent 0.5.0 (still unreleased).
- Credit notes: an NC line has nothing to refund (remaining 0); discounted lines refund their
  taxable value + tax as today (stored per-line values). `lines` mode on an NC line → 400
  `credit_note_invalid` ("… was complimentary — nothing to refund"); `full` skips NC lines (no
  restock for them); the refund list rows gain `discount_type`.
- Day close / X / Z (`day-close.md`): sales summary gains `item_discount`, `no_charge`,
  `no_charge_lines` (count of nc lines); `discounted_bills` counts bills with a bill **or** item
  (percent / fixed) discount — NC alone is reported under `no_charge`. Z-report print payload
  gains the same keys; agent 0.5.0 prints them.
- Plan gates: none (core billing).

## POS UI

- Ticket line action (unbilled lines and lines on the open bill): **Discount / NC** sheet —
  `NC` · `%` · `₹` tabs, value keypad, preset reasons (`NC_REASONS`: Staff meal, Owner's guest,
  Guest complaint, Kitchen error, Tasting / promo; `DISCOUNT_REASONS` for % / ₹) + free text,
  preview of the new line amount, **Remove** when set. PIN pad via `withManagerApproval`.
- Line shows the adjustment: struck gross amount + net, "Complimentary" chip or "−10 %".
- Open bill panel: **No charge (whole bill)** with reason → PIN; hidden once a payment exists.
- Ticket/bill totals show item discounts and complimentary separately.
- Offline: actions disabled with "Discounts need a connection".

## Out of this slice

- Price override (`Approval.PRICE_OVERRIDE`), coupons / promo codes, happy hour rules
- Discount limits per role (e.g. cashier ≤ 10 % without PIN), NC monthly cap
- NC / discount report with staff breakdown (reports v3)
- RN app (`meelmate-app`) support
