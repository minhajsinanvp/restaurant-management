# Discounts / service charge — MeelMate ERP V2

Adjust open invoice total before pay/close. Software only.

Feature key: `billing.pos`

## Concept

Staff apply **discount** and/or **service charge** on an **open** invoice.

Order of math:

1. `subtotal` = sum of line nets (qty × price, before tax) — unchanged snapshot of items
   (item adjustments come off first: the discount works on Σ line nets — line-discounts.md)
2. `discount_amount` from type/value (capped at subtotal, i.e. at Σ line nets)
3. `service_charge_amount` from type/value (on **after-discount** base when %)
4. `tax_amount` = taxable × weighted line tax rate  
   `taxable = subtotal − discount_amount + service_charge_amount`  
   `rate = sum(line_tax) / subtotal` when subtotal > 0 (else 0)
5. `total = taxable + tax_amount`

Tax profile (GST slabs) later replaces weighted rate.

## Invoice fields

```
ChargeType = "none" | "percent" | "fixed"

discount_type: ChargeType          # default none
discount_value: Decimal            # % or ₹ depending on type
discount_amount: Decimal           # computed, stored
discount_reason: string            # optional note

service_charge_type: ChargeType
service_charge_value: Decimal
service_charge_amount: Decimal     # computed, stored
```

API still exposes `subtotal`, `tax_amount`, `total`, `amount_paid`, `amount_due`.

## Rules

- `POST /api/v1/billing/invoices/<id>/pricing/` — set discount + service charge together
- Only `status = open`
- `percent` value: `0`–`100`
- `fixed` discount: `≥ 0` and `≤ subtotal`
- `fixed` service: `≥ 0`
- `none` clears that side (value ignored → 0)
- After recalc: if `amount_paid > total` → refuse (reduce payments first)
- Closed / void invoices: refuse

## Request body

```
{
  discount_type?: ChargeType,       # omit = leave unchanged
  discount_value?: string,
  discount_reason?: string,
  service_charge_type?: ChargeType,
  service_charge_value?: string
}
```

Omit a side to leave it; send `type: "none"` to clear.

## Manager approval (configured value)

Approval covers the **configured** discount (`discount_type` + `discount_value`), not the
amount it happens to compute to at that moment. Code: `billing/controls.py`
(`discount_needs_approval`, `guard_and_audit_pricing`).

- Needs `Approval.DISCOUNT` + a `discount_reason` (else 400):
  - turning a discount on, or switching type (none→fixed, fixed→percent, percent→fixed);
  - raising `discount_value` within the same type — even when the computed amount is
    already capped at the bill (e.g. fixed ₹500 on a ₹300 bill is approved as ₹500).
- Free (no PIN): removing or lowering the discount, changing only the reason, any
  service-charge change.
- The token must be bound to this invoice (`object_id`) and its `amount` must be ≥ the new
  `discount_value`, with `amount_unit` = `percent` for percent discounts or `money` for
  fixed. A ₹10 fixed approval cannot be used for 10 %.
- **Percent discounts approve the percentage.** Their amount grows with the bill by design
  (lines added later get the same %); no re-approval is asked for that.
- Fixed discounts: `discount_amount = min(value, subtotal)` ≤ the approved value always,
  because the value cannot go up without a new approval. No close-time re-check is needed:
  the pricing endpoint is the only write path for `discount_type`/`discount_value`.
- Audit: `invoice.pricing` row with `before`/`after`, `approved_by`, and
  `approved_discount: { type, value, approved_by }` when approved. Owners/managers
  self-approve (their own id is recorded).

## POS

- Open bill panel: discount (% or ₹) + reason (preset chips `DISCOUNT_REASONS` + free
  text), service charge (% or ₹). Cashier/waiter gets the PIN pad when approval is needed.
- Apply → refresh totals / amount due
- Receipt shows discount + service when non-zero
- Mobile (`meelmate-app`): same controls on ticket pay panel (Phase 5)

## Out of this slice

- Coupon codes (line-level discounts + complimentary/NC: `line-discounts.md`, which also changes step 1–2 of the math: bill discount applies to line nets)
- Tips / overpay
