# Tips & overpay — MeelMate ERP V2

Guest gratuity and cash tender above bill due. Builds on split pay (`billing.md`).

Feature key: `billing.pos`

## Concept

| Term | Meaning |
|------|---------|
| **Bill amount** (`Payment.amount`) | Applied to invoice — reduces `amount_due` |
| **Tip** (`tip_amount`) | Gratuity — **not** part of invoice `total` |
| **Tendered** (`tendered_amount`) | Cash (or card auth) guest handed over |
| **Change** (`change_amount`) | `tendered − amount − tip` returned to guest |

Invoice `total` / discount / tax unchanged by tip.

## Rules

```
amount > 0 and amount ≤ amount_due
tip_amount ≥ 0
tendered_amount ≥ amount + tip_amount   # if omitted → exact (tendered = amount + tip, change = 0)
change_amount = tendered − amount − tip
```

- Tip never increases `amount_due` or blocks close
- Overpay without tip → change only (cash typical)
- UPI/card: tip OK; tendered usually exact (change 0)
- Close still requires `amount_due = 0`

## Aggregates

```
amount_paid = sum(payments.amount)          # toward bill only
tips_total  = sum(payments.tip_amount)
amount_due  = max(0, invoice.total − amount_paid)
```

## API

`POST /api/v1/billing/invoices/<id>/payments/`

```json
{
  "method": "cash",
  "amount": "500.00",
  "tip_amount": "50.00",
  "tendered_amount": "600.00",
  "reference": ""
}
```

Invoice GET includes `tips_total` and payment fields `tip_amount`, `tendered_amount`, `change_amount`.

Receipt includes tip / change per payment + `tips_total`.

## POS

- Tip field on pay panel
- Cash: optional tendered (blank = exact)
- Show change after pay; list tip on payment rows
- **Pay due · close** sends tip + tendered with remaining due

## Out of this slice

- Tip pool / staff split, tip on receipt QR, auto % tip presets, gateway tip capture
