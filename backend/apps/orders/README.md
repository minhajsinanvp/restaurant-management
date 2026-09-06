# Orders

Order + KDS lifecycle. Types: `docs/v2/types/orders.md`.

## Events

- `bill` calls Billing `create_invoice` + `add_invoice_line`
- Stock deduct remains on Billing invoice close

## Endpoints

- `/api/v1/orders/` …
- `/api/v1/orders/kds/`
