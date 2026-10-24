# Orders

Order + KDS lifecycle. Types: `docs/v2/types/orders.md`.

## Events

- `bill` calls Billing `create_invoice` + `add_invoice_line`
- Stock deduct remains on Billing invoice close

## Endpoints

- `/api/v1/orders/` …
- `/api/v1/orders/kds/`
- `/api/v1/orders/<id>/move-table/`, `merge/`, `move-lines/` — `table_moves.py`
  (`docs/v2/types/table-moves.md`). `Order.CLOSED_STATUSES` / `ACTIVE_STATUSES` are the only
  status lists to test against; `OrderTable` = tables joined into an order by a merge.
- `/api/v1/orders/quick-sale/` — counter quick bill (`quick_sale.py`, `docs/v2/types/quick-bill.md`):
  order + lines (+ kitchen, bill, pay, close) in one transaction, reusing the services below.
- `/api/v1/orders/lines/<id>/note/` — kitchen note on a pending line; every note goes through
  `services.normalize_kitchen_note` (trim, collapse spaces, ≤ 80 — `docs/v2/types/kitchen-notes.md`)
- Takeaway tokens (`docs/v2/types/takeaway-tokens.md`): `create_order` gives a takeaway a daily
  `token_number` per (branch, business date) from `tokens.py` (`TokenSequence`, locked with
  `select_for_update`; wraps at `Tenant.token_max`). `Order.token_label` is "" once the order
  has a table. `GET /orders/?token=N` = today's active order with that token in this branch.
