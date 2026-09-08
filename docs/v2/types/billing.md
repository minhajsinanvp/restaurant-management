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
  subtotal: Decimal           # sum of line nets before tax
  discount_type / discount_value / discount_amount / discount_reason
  service_charge_type / service_charge_value / service_charge_amount
  tax_amount: Decimal         # on (subtotal − discount + service)
  total: Decimal              # taxable + tax
  notes: string
  closed_at: datetime | null
  created_at / updated_at
}
```

See `docs/v2/types/discounts.md` for pricing math + `POST .../pricing/`.

## Invoice number (FY series)

Format: `{YY}{YY+1}-{seq:04d}` using **tenant timezone** and **India FY** (1 Apr → 31 Mar).

Examples (Asia/Kolkata):

- 8 Sep 2026 → `2627-0001`, `2627-0002`, …
- 15 Mar 2027 → still `2627-0xxx` (same FY)
- 1 Apr 2027 → `2728-0001` (new FY, sequence resets)

Legacy `INV-0001` numbers (if any) stay valid; new creates use FY format only.
Sequence width grows past 9999 if needed.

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
  unit_price: Decimal         # from variant.price or item.base_price
  tax_rate: Decimal           # percent, e.g. 5.00 for 5% GST
  line_subtotal: Decimal      # qty * unit_price
  line_tax: Decimal
  line_total: Decimal         # subtotal + tax
}
```

Tax model (India): rate from **TaxProfile** slabs (`docs/v2/types/tax-profile.md`). Line stores resolved `tax_rate` snapshot. Combined % for calc; receipt may split CGST/SGST halves.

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

## API (this slice)

- `POST /api/v1/billing/invoices/` — create open invoice (+ optional lines)
- `GET  /api/v1/billing/invoices/` — list
- `GET  /api/v1/billing/invoices/<id>/`
- `POST /api/v1/billing/invoices/<id>/lines/` — add line
- `POST /api/v1/billing/invoices/<id>/payments/` — record payment
- `POST /api/v1/billing/invoices/<id>/pricing/` — discount + service charge (open only)
- `POST /api/v1/billing/invoices/<id>/close/` — close, deduct stock via recipes
- `POST /api/v1/billing/invoices/<id>/discard/` — void unpaid open bill

## Close behaviour

1. Recalc totals from lines  
2. Status → `closed`, set `closed_at`  
3. For each line → `inventory.deduct_for_menu_sale` (qty)  
4. Insufficient stock → 400 (manager reconciles; offline sync can flag later)

## Out of this slice

- Online payment gateway, tip/overpay, FY start-month tenant setting UI, KOT/orders link, print agent binary
- Equal-split without assigning lines (see `split-bill.md` for seat/item split)
