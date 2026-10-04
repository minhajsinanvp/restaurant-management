# Discounts / service charge — MeelMate ERP V2

Adjust open invoice total before pay/close. Software only.

Feature key: `billing.pos`

## Concept

Staff apply **discount** and/or **service charge** on an **open** invoice.

Order of math:

1. `subtotal` = sum of line nets (qty × price, before tax) — unchanged snapshot of items
2. `discount_amount` from type/value (capped at subtotal)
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

## POS

- Open bill panel: discount (% or ₹) + reason, service charge (% or ₹)
- Apply → refresh totals / amount due
- Receipt shows discount + service when non-zero
- Mobile (`meelmate-app`): same controls on ticket pay panel (Phase 5)

## Out of this slice

- Line-level discounts, coupon codes, manager PIN, complimentary items
- Tips / overpay
