# Split bill — MeelMate ERP V2

One ticket, **many invoices** (by seat or by selected lines). Separate from **split pay** (many payments on one invoice).

Feature key: `billing.pos`

## Rules

- Each non-void `OrderLine` bills at most once (`order_line.invoice_id`)
- `POST .../bill/` without selection = bill **all unbilled** active lines (legacy full bill)
- With `line_ids` and/or `seat` = bill only matching **unbilled** lines
- Order status → `billed` only when **no unbilled** active lines left **and** every linked invoice is **closed**; table frees then
- Open bill alone does **not** free the table (stay occupied while paying)
- **Discard unpaid open bill:** `POST .../invoices/<id>/discard/` — voids invoice, clears line links; staff can re-select seats/items (POS: leave floor / Discard bill)
- Order.invoice = latest invoice on that order (compat)
- Pay / close each invoice independently (split pay still works per invoice)

## OrderLine (extra)

```
OrderLine.invoice_id: UUID | null   # set when line included in a bill
OrderLine.seat: string              # "A" / "1" / guest name — optional
```

## API

```
POST /api/v1/orders/<id>/bill/
  body: {
    line_ids?: UUID[]     # optional subset
    seat?: string         # optional; if key present, filter seat ("" = unassigned)
  }
  → Order (with lines.invoice filled)

POST /api/v1/orders/lines/<id>/seat/
  body: { seat: string }
```

## POS

- Optional seat chips when adding — **A…N from table capacity** (2 seats → A, B only; takeaway → No seat only)
- Select unbilled lines (or Bill seat X) → Open bill → pay → close
- Remaining unbilled lines stay on ticket; can bill again

## Out of this slice

- Auto equal-split amount without line assignment, tip per guest, move line between tickets
