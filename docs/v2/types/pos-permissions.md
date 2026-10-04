# POS role permissions — MeelMate ERP V2

Shop-level rules for who may bill on POS (web + mobile).

## Setting

```
Tenant.waiters_can_bill: bool   # default True
```

When **True** (default): waiters may open bills, record payments, and close invoices — same as cashier.

When **False**: waiters may still create orders, add lines, send kitchen, cancel unbilled tickets; they **cannot**:

- `POST /orders/<id>/bill/`
- `POST /billing/invoices/` (create)
- `POST /billing/invoices/<id>/payments/`
- `POST /billing/invoices/<id>/pricing/`
- `POST /billing/invoices/<id>/close/`
- `POST /billing/invoices/<id>/discard/`

Owner, manager, cashier, kitchen, staff are not restricted by this flag.

## API

- `GET /api/v1/tenant/me/` → includes `waiters_can_bill`
- `GET /api/v1/tenant/settings/` → `{ waiters_can_bill }` (auth)
- `PATCH /api/v1/tenant/settings/` → `{ waiters_can_bill: bool }` (owner/manager only)

Denied bill actions → `403` · `bill_forbidden`.

## Admin UI

`/admin/staff` — **POS permissions** checkbox: “Waiters can create bills”.

## Clients

Web POS ticket + mobile ticket hide Bill / Pay when the signed-in user is a waiter and the flag is off.
