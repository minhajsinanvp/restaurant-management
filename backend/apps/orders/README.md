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
