# Running numbers (orders and stock documents)

_Slice 1 "money safety", decision CAT 6 + ORD risk (docs/v2/map/DECISIONS.md)._

## What
Non-fiscal document numbers per shop:

| Key | Document | Example |
|---|---|---|
| ORD | Order (`orders.Order.number`) | ORD-0001 … ORD-9999, ORD-10000 |
| PO  | Purchase order | PO-0001 |
| RCV | Stock receive | RCV-0001 |
| XFR | Stock transfer | XFR-0001 |
| V | Expense / salary voucher (`expenses.Expense.number`, expenses.md) | V-0001 |

Bill / credit-note numbers are **not** these; they stay in `fiscal.DocumentSequence` (invoice-numbering.md).

## Rules
- One `core.RunningNumber` row per (shop, key); `last_value` = last number handed out.
- `core.running_numbers.next_running_number(tenant, key, Model)` locks the row (`select_for_update`), adds 1, formats `KEY-` + at least 4 digits.
- A shop with no row yet: the row is seeded from the highest number already used, read as a **number** (the old code took the text maximum, so after ORD-9999 it repeated ORD-10000 and every new order failed).
- If the next number is already taken (old data, demo rows), it steps forward to the next free one.
- Gaps are allowed (cancelled orders, rolled-back saves). Not a GST series.
- Superadmin **Reset for go-live** deletes the rows, so numbers start again at 0001 (as before).
- No API change: the `number` field looks the same.
