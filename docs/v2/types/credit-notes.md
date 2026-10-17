# Credit notes / refunds (GST Section 34)

Code: `backend/apps/fiscal/` (models `CreditNote`, `CreditNoteLine`; `services.create_credit_note`).
Closed invoices are never edited. Corrections and refunds are credit notes against a **closed** bill,
with their own number series `CN2627-0001` (see invoice-numbering.md).

## Rules
- Only for `status=closed` invoices. Otherwise **409 `invoice_not_closed`**.
- The invoice row is locked, so two refunds at once can't credit more than is left.
- Modes:
  - `full`: everything not yet credited, including the bill's round-off, so the refund equals what was paid.
  - `lines`: selected invoice lines + quantities. Quantity can't exceed what is left on each line.
  - `amount`: a tax-inclusive amount, spread proportionally over the remaining line values. Value-only lines (`quantity = 0`). No restock.
- Tax is a **reversal**. Rates and taxable values are copied from the invoice lines (`taxable_value`, CGST/SGST/IGST rate and amount) and scaled by qty/line qty. The last slice of a line takes the exact remainder. Bills from before per-line GST fall back to line net × the bill's (discount, service charge) ratio, with CGST/SGST halves of `tax_rate`.
- Total credited never exceeds `invoice.total`.
- Item adjustments (line-discounts.md): a complimentary (nc) line has nothing to refund —
  `remaining_quantity` / `remaining_total` are 0, `lines` mode on it → 400 ("… was complimentary —
  nothing to refund"), `full` skips it (no restock), an all-nc bill → 400. Discounted lines use
  their stored per-line values (the legacy fallback works on line nets).
- `reason_code`: `returned` | `wrong_item` | `quality` | `overcharge` | `other`. `other` needs a `reason_note` of at least 3 characters.
- `refund_method`: `cash` | `upi` | `card` | `none` (credit only, no money back).
- `restock: true` puts the recipe ingredients back with `inventory.restock_for_menu_return` (StockMovement `adjust`, reason `return:<CN no>:…`).
- Needs `Cap.REFUND` (owner/manager/cashier) **and** `Approval.REFUND`. Owners and managers approve themselves. A cashier sends `X-Manager-Approval`.
- Audited as `invoice.refund`, with `approved_by`.
- Idempotency:
  - `idempotency_key` goes in the body or the `Idempotency-Key` header.
  - A repeat for the same bill returns the original note: 200 with `meta.replayed=true`, and no PIN needed.
  - The same key on another bill returns 409 `idempotency_conflict`.

## API (prefix `/api/v1/billing/`)
| Method | Path | Cap | Notes |
|---|---|---|---|
| GET | `invoices/<id>/credit-notes/` | billing.history | `{credit_notes[], lines[{invoice_line_id,name,quantity,unit_price,line_total,credited_quantity,remaining_quantity,remaining_total,modifiers[{name,price}],discount_type}], credited_total, remaining_total}` |
| POST | `invoices/<id>/credit-notes/` | billing.refund + Approval.REFUND | body below → 201 `CreditNote` |
| GET | `credit-notes/?invoice=&from=&to=&q=&branch=&limit=&offset=` | billing.history | newest first; `meta {count, limit, offset, next_offset}` |
| GET | `credit-notes/<id>/` | billing.history | `CreditNote` |
| GET | `credit-notes/<id>/receipt/` | billing.read | printable payload |
| POST | `credit-notes/<id>/reprint/` | billing.write + Approval.REPRINT | bumps `reprint_count`, returns receipt payload |

```
POST body {
  mode: "full" | "lines" | "amount",
  lines?: [{ invoice_line_id: UUID, quantity: "1" }],   # mode=lines
  amount?: "100.00",                                    # mode=amount (tax-inclusive)
  reason_code, reason_note?, refund_method, restock?: bool, idempotency_key?
}

CreditNote {
  id, number, invoice, branch, original_invoice_number, original_invoice_date,
  series, financial_year, mode, reason_code, reason_note, refund_method, restock, currency_code,
  taxable_total, cgst_total, sgst_total, igst_total, tax_total, round_off, total,
  issued_at, reprint_count, created_by, created_by_name, approved_by, approved_by_name,
  lines[{ id, invoice_line, name_snapshot, hsn_sac_code, quantity, unit_price, taxable_value,
          cgst_rate, sgst_rate, igst_rate, cgst_amount, sgst_amount, igst_amount, line_total,
          modifiers[{ option_id, group_id, group_name, name, price }] }]   # copied from the invoice
                                                                          # line, display only (modifiers.md)
}

Receipt {
  document_title: "CREDIT NOTE", id, credit_note_number, issued_at, is_duplicate, reprint_count,
  currency_code, original_invoice_id, original_invoice_number, original_invoice_date,
  supplier {legal_name, trade_name, branch_name, gstin, fssai_license, address_lines[], state_code,
            state_name, phone, tax_regime}   # same block as the invoice receipt; from the note's frozen
                                             # supplier_snapshot (= invoice.supplier_snapshot)
  buyer {name, gstin, address, phone, place_of_supply_state},
  place_of_supply {state_code, state_name} | null,   # invoice's frozen PoS (blank → outlet state); null for non-INR
  inter_state: bool,                                  # IGST reversed / PoS ≠ supplier state
  mode, reason_code, reason_label, reason_note, refund_method, refund_method_label, restock,
  lines[{name, hsn_sac_code, quantity, unit_price, taxable_value, cgst_rate, sgst_rate, igst_rate,
         cgst_amount, sgst_amount, igst_amount, line_total, value_only, modifiers[{name, price}]}],
  tax_summary[{rate_percent, taxable_value, cgst_amount, sgst_amount, igst_amount}],
  taxable_total, cgst_total, sgst_total, igst_total, tax_total, round_off, total,
  created_by, approved_by
}
```
All money is sent as strings. Supplier and buyer details are frozen when the note is issued.

## Reporting
`GET /reporting/day/` nets off credit notes issued in the period (shop TZ, branch-scoped). It adds:
- `credit_notes_count`, `credit_notes_total`, `credit_notes_tax_total`
- `refunds_by_method {cash, upi, card, none}`
- `net_sales_total = sales_total − credit_notes_total`, `net_tax_total`

Day close (expected cash) should subtract `refunds_by_method.cash`.

## UI
- Admin `/admin/bills` and POS `/pos/bills`: bill history → open a bill → Refund.
- Print view: `/pos/credit-note/<id>` (58/80 mm).
- Thermal: issuing or reprinting a note enqueues `PrintJob(kind=credit_note)` (print-jobs.md).
