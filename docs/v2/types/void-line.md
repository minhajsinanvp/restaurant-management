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

## Out of this slice

- Manager PIN for void after kitchen fire, void of billed lines / credit note
