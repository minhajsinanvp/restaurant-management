# Void line — MeelMate ERP V2

Staff voids a wrong / cancelled item on an open ticket. Software only (PIN later).

Plan module: `billing.pos` (ticket action; plan-modules.md).

## Rules

- `POST /api/v1/orders/lines/<id>/void/` — `{ reason: string }` (required, min 3 chars)
- Sets `status = void`, stores `void_reason`
- Refuse if order `billed` / `cancelled`
- Refuse if line already `void`
- Refuse if line already on an invoice (`invoice_id` set) — discard bill first or void before bill
- Void any **unbilled** active line (pending or already sent kitchen) — always allowed until bill
- Void of a line already fired to kitchen needs manager approval `void_line` (manager-approval.md); pending lines void freely
- Kitchen status bumps still use `POST .../status/` — **cannot** set `void` via status (use void endpoint)
- Writes `AuditLog` action `order.line.void`
- Voided lines: no bill, no KDS board, stock reservation released (excluded from soft reserve)

## OrderLine fields

```
void_reason: string   # blank until voided
```

## POS

- Ticket: red trash **icon-only** on unbilled line → bottom sheet reason → Void item
- Voided lines stay visible (struck / muted) with reason
- No `window.prompt` — in-app sheet (same pattern as variant picker)

## Cancel several dishes together (2027-01-01)

On the web ticket, − and the bin on a dish **already sent** (unbilled) only mark plates: the row
says "Cancel 2 of 3" and + puts one back. Any number of dishes can be marked. Nothing leaves until
**Send cancel to kitchen · N**: one reason, one manager PIN, and **one CANCEL slip per kitchen**
(supplier too) with every dish on it. While plates are marked, Send to kitchen, Print bill, Cash,
UPI, Move and More wait ("Send the cancel to the kitchen first, or tap Undo"). Leaving the ticket
drops the marks, and so does another quantity on the row. When the answer is lost (network, 5xx) the
marks go and the order reloads: it may already be cancelled. Online only, as before. Dishes not sent yet keep the plain − / + / bin.

`POST /api/v1/orders/<id>/cancel-items/`
`{ lines: [{ line_id, quantity, of }], reason }` → 200 the order. `quantity` = plates to cancel,
`of` = the line quantity on the cashier's screen.

- All or nothing, in one transaction. All plates of a line → `void`; part → quantity lowered (item
  discount worked out again).
- 409 `order_changed` when a line is not that order's sent, unbilled line with quantity `of`, or
  `quantity` > `of`. A repeated request lands here, so nothing is cancelled twice.
- 400 for a reason under 3 characters, no lines, or the same line twice.
- Approval `void_line`, bound to the **order** id and the value Σ quantity × unit price.
- Audit per line: `order.line.void` / `order.line.quantity_decrease`.

The one-line endpoints (`void/`, `quantity/`) stay for the phone app.

## Out of this slice

- Manager PIN for void after kitchen fire, void of billed lines / credit note
