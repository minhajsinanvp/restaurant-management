# Billing

POS invoices, GST-simple tax, cash/UPI/card recording. Types: `docs/v2/types/billing.md`.

## Events

- On close: calls `inventory.services.deduct_for_menu_sale` (direct service for now)
- Later: emit `sale_completed` domain event instead of direct import

## Endpoints

- `/api/v1/billing/invoices/` …
- `/api/v1/billing/invoices/unpaid/` (open bills of the branch) and
  `/api/v1/billing/invoices/<id>/settle/` (pay due + close) — `docs/v2/types/quick-bill.md`
