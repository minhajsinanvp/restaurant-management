# Receipt (GST bill) — MeelMate ERP V2

The printable bill: a Tax Invoice, a Bill of Supply (composition), a plain BILL (not GST registered), or a pre-bill while the bill is still open. One payload feeds the browser print page and the ESC/POS print agent.

Feature key: `billing.pos` · Code: `backend/apps/billing/receipt.py`

## Rules
- The client renders **only** server values. It never computes tax.
- Closed/void bills render from `Invoice.supplier_snapshot` (frozen at close). Editing the shop profile later never changes an old bill.
- Open bills carry a provisional number (the fiscal number is allocated at close, see `invoice-numbering.md`). They print as **"PRE-BILL (NOT A TAX INVOICE)"**.
- All money values are strings with 2 dp. Rates are short strings (`"5"`, `"2.5"`).

## API
`GET /api/v1/billing/invoices/<id>/receipt/`. Needs the tenant header and auth. Returns 404 for another shop's bill.

`GET` is **read-only** (safe for previews in bill history / admin): it never claims the original.

`POST /api/v1/billing/invoices/<id>/receipt/print/` (body `{}`; any role that can read bills) is the
browser **Print** of a bill. Same payload, plus `meta.claimed`:
- Closed bill, original not yet issued → atomically claims it (row lock on the invoice + audit
  marker `invoice.receipt_original`), `meta.claimed = true`, `is_duplicate = false`.
- Closed bill, original already issued → `meta.claimed = false`, `is_duplicate = true`. The client
  must then print via `POST …/reprint/` (PIN for non-managers, `reprint_count += 1`).
- Open bill → pre-bill payload, nothing claimed (`meta.claimed = false`, `is_duplicate = false`).
  It records the pre-bill on the bill (`pre_bill_printed_at` = now, `pre_bill_total` = total;
  quick-bill.md § Printing when a bill is paid). The receipt page calls it for open bills too
  (2026-10-24), then `window.print()` — a failed call (offline) still prints.

**Original already issued** (drives `is_duplicate` on both endpoints) = `reprint_count > 0`, or a
`bill` print job for the invoice with status `printed`, or the original agent job (payload
`is_duplicate: false`, built at close) is `printing` (claimed by an agent poll) or `failed` while
still claimed (timed out without an ack), or an earlier `receipt/print/` claim.
A `pending` or unclaimed `failed` agent job does **not** block the browser original (shops without
an agent still get the job): the claim rewrites those jobs to `is_duplicate: true` under the
invoice + job row locks, and the agent poll claims jobs with `FOR UPDATE SKIP LOCKED`, so exactly
one original is ever issued (print-jobs.md § BILL payload). Print-agent renderers: keep printing
the payload as given; a reprint or demoted job's payload already carries `is_duplicate: true`.

```
Receipt {
  shop_name, shop_code, currency_code
  document_type: "tax_invoice" | "bill_of_supply"
  layout: "full" | "compact"      # § Compact bill: always "compact" (renderers keep "full" for payloads without the key)
  document_title: "TAX INVOICE" | "BILL OF SUPPLY" | "BILL" (unregistered; document_type stays bill_of_supply, supplier.gstin "") | "PRE-BILL (NOT A TAX INVOICE)" | "INVOICE" (non-INR)
  is_provisional: bool            # status == open
  invoice_number, series, financial_year, status
  is_duplicate: bool              # original already issued (see above) → print a "DUPLICATE" banner
  reprint_count: int
  closed_at, issued_at: ISO datetime | null
  issued_at_local: "14-10-2026 07:45 PM"   # tenant timezone
  timezone
  paper_mm: 58 | 80               # browser print width (2026-10-24, print-jobs.md § Paper width): the
                                  # agent holding the bill branch's receipt station → its superadmin
                                  # paper_mm (any app version), else its reported paper, else the
                                  # shop's Tenant.receipt_paper_mm (superadmin; default 80). Today's
                                  # printer, not frozen with the bill (also inside BILL job payloads;
                                  # agents ignore it)
  table_label, order_number
  at_table: bool                  # § Compact bill: the linked order sits at a table → "Table: T4" row
  token_number: int | null, token_label: string   # takeaway-tokens.md: from the linked order while it
                                  # has no table ("Token 23"), else null / ""; print a large TOKEN block under the header
  supplier: { legal_name, trade_name, branch_name, gstin, fssai_license, address_lines[], state_code, state_name, phone, tax_regime }
  buyer: { name, gstin, address, phone } | null        # B2B / named customer
  place_of_supply: { state_code, state_name } | null
  inter_state: bool               # true → IGST
  reverse_charge: false
  lines: [{ name, hsn_sac_code, quantity, unit_price, amount (qty×rate), taxable_value, tax_rate | null (null on Bill of Supply), line_total (taxable+tax), modifiers: [{ name, price }] (modifiers.md; already inside unit_price),
            discount: { type: "percent"|"fixed"|"nc", value ("10" | "50.00" | "100"), reason, amount } | null (line-discounts.md; taxable_value is already net of it),
            packing_amount ("0.00" when none; packing-charge.md — already inside taxable_value) }]
  subtotal                        # gross Σ amount (tax-inclusive when prices_include_tax)
  prices_include_tax: bool        # tax-profile.md § Tax-inclusive prices: GST rows are "included", not added
  line_discount_amount, no_charge_amount   # item discounts / complimentary, before the bill discount
  is_no_charge: bool              # whole bill complimentary → "COMPLIMENTARY - NO CHARGE" banner
  discount_amount, discount_reason
  service_charge: { applied, label: "Service charge (voluntary)", type, value, amount }
  service_charge_amount           # legacy
  packing_charge_amount           # Σ line packing_amount (packing-charge.md); "Packing charge" row after
                                  # the service charge, before taxable value, only when > 0
  taxable_value
  tax_summary: [{ rate, taxable_value, cgst_rate, cgst_amount, sgst_rate, sgst_amount, igst_rate, igst_amount, tax_amount }]   # [] on Bill of Supply
  cgst_total, sgst_total, igst_total, tax_amount
  round_off                       # signed, e.g. "-0.48"
  total, grand_total              # same value (rupee-rounded for INR)
  amount_in_words                 # always "" (§ Compact bill; was "Rupees … Only"), kept for older apps
  amount_paid, amount_due
  payments: [{ method, amount, reference }]
  fssai_line: "FSSAI Lic. No. 11223344556677" | ""
  legend: composition legend | ""   # "Prices are inclusive of GST" is no longer printed (§ Compact bill)
  footer                          # the shop's bill_footer, else "" (no default message)
  upi_qr: { uri, vpa, payee_name, amount } | null
  # legacy summary keys kept for the print agent: gst_total, gst_rate_percent, tax_split_halves, cgst_/sgst_rate_percent, cgst_/sgst_amount
}
```

`upi_qr` is present only when the bill is **open**, `amount_due > 0`, the currency is INR and the shop has `upi_vpa`. URI: `upi://pay?pa=<vpa>&pn=<payee>&am=<amount_due>&cu=INR&tn=<invoice number>`. Values are URL-encoded.

## Compact bill (2026-10-24)
Asked for Mazak (a quick bill printed about 40 lines): keep only what the law needs. First the quick
bill, then (same day) table and ticket bills: **every** bill carries `layout: "compact"` (quick
bill, table, Floor takeaway, split and merged bills, reprints). `Order.is_quick_bill` (set by
`POST /orders/quick-sale/`) stays as the order's origin; it no longer picks the layout.

**Server** (so older print apps print shorter too): `amount_in_words` "", `place_of_supply` null
unless inter-state or a buyer is named, no "Prices are inclusive of GST" legend (the composition
legend stays: it is required), `footer` = the shop's own message or "" (no default thank-you).
`reverse_charge`, `fssai_line`, `table_label` and `supplier.state_*` stay in the payload.
`at_table` = the linked order has a table.

**Renderers** (print agent ≥ 0.9.0, `ReceiptView`) on `layout == "compact"`:
- Header: name, address, phone, GSTIN, then `FSSAI: <no>` (moved up from the footer). No `State:` line
  (the GSTIN starts with the state code). GSTIN / FSSAI print only when set in Shop profile.
- Title + TOKEN. Table bill (`at_table`): `Table: T4` and the date on one row (the table gets its own
  line, then `Date:`, when both don't fit), no order number. Otherwise pre-bill: date and order
  number on one row; paid: `Invoice No` / `Bill No` + `Date`. Paid table bill: `Invoice No` +
  `Table: T4  <date>`. No "Payment pending"; no table row for a takeaway / counter order.
- Items: no 58 mm heading and no rule under the heading (80 mm keeps its column heading);
  `3 x 160.00` only when the quantity is not 1; SAC only when the buyer has a GSTIN (a B2C bill
  needs none below ₹5 crore turnover); `GST 18%` under a line only when rates are mixed.
- Money: `Subtotal` only with a discount / complimentary / service charge / packing row;
  `Taxable value` (taxed bills only); `CGST 2.5%` / `SGST 2.5%` (or `IGST 5%`) rows, `… on 747.62`
  when there are several rates. No tax table, no Total GST, no amount in words.
- Paid rows with no rule above; `Balance due` only after a part payment (an unpaid pre-bill's
  balance is the grand total).
- UPI: `Scan to pay`, QR, `UPI ID` (no amount and "No QR?" lines).
- Footer: the composition legend and the shop's message, each only when present. No reverse
  charge line (user's choice 2026-10-24; it is always "No" for B2C), no FSSAI line (in the header).

58 mm pre-bill, 3 items with 5 % GST inside the prices: 19 printed lines on the quick bill (token
block), 17 on a table bill (40 before).

## UI
- POS `/pos/receipt/[invoiceId]` → `components/pos/ReceiptView.tsx`, styles `styles/receipt.css`.
- Paper width comes from the payload's `paper_mm` (58 | 80; the branch Bills printer's paper set by superadmin, else the shop's browser-bill paper, print-jobs.md § Paper width) and sets `@page size`. No toggle: the shop doesn't choose the paper (2026-10-24; the per-device 58 / 80 toggle and `localStorage meelmate.receipt.paper` are gone).
- `layout: "compact"` → the § Compact bill layout (GST as rows, no table). Else it shows: DUPLICATE/VOID banner, supplier block, title, bill no/date/table/place of supply, buyer block, lines with SAC + GST %, discount, voluntary service charge, taxable value, per-rate GST table (CGST/SGST, or IGST when inter-state), round off, grand total, amount in words, payments/balance, UPI QR, composition legend, reverse-charge line, FSSAI line, footer.
- The UPI QR is an SVG from `lib/qr.ts`. This is a dependency-free encoder: byte mode, ECC M, versions 1–10. It was verified with Chrome's BarcodeDetector across all versions and masks.
- Money uses `Intl.NumberFormat('en-IN', { style: 'currency', currency })`. No hardcoded symbol.

## Print agent
`PrintJob(kind=BILL).payload` is this same dict (built at close / reprint). Agent ≥ 0.3.0
(`print-agent/macos/meelmate_print/render.py`) prints every block above on 58 mm (32 cols) or
80 mm (48 cols): banner, supplier, title, number (never an `OPEN-…` ref), POS, buyer, lines
(SAC once when uniform), per-rate CGST/SGST or IGST table, round off, double-height GRAND
TOTAL, words, payments, UPI QR (native ESC/POS `GS ( k`, with the VPA as text fallback),
legend, reverse charge, FSSAI, footer. Payloads without the new keys print the legacy layout.
Agent 0.5.0 also prints item adjustments under the line, "Item discounts" / "Complimentary"
totals rows and the `COMPLIMENTARY - NO CHARGE` banner (line-discounts.md), and a double-size
`TOKEN 23` under the document title for takeaway bills (takeaway-tokens.md). Agent 0.9.0 prints
the § Compact bill layout when `layout == "compact"` (every bill); older agents print the full
layout of the trimmed payload.
