# Manager approval (PIN)

Sensitive floor actions need an owner/manager. Owners/managers acting themselves are auto-approved; anyone else needs a manager to type their PIN on the device.

Code: `backend/apps/core/approvals.py`.

## Actions (`Approval.*`)
`void_line` · `cancel_order` · `discount` · `service_charge_remove` · `discard_invoice` · `refund` · `reprint` · `no_charge` · `price_override` · `cash_variance` · `open_drawer` · `remove_bill_items`

## Shop setting: when the PIN is asked (2026-10-25; superadmin only since 2026-10-30)

One switch on the shop, **set by the superadmin** (Superadmin → shop → **Manager PIN** tab):

```
manager_pin_required: bool = true   # false: no action ever asks for a PIN; true: every action asks
```

```
GET|PATCH /api/v1/ops/tenants/<tenant_id>/manager-pin/      IsPlatformSuperuser
  PATCH body: { manager_pin_required: bool }   # anything else → 400 validation_error
                                               #   details.manager_pin_required
  → 200 { manager_pin_required: bool,
          managers_with_pin: int }   # active owners/managers of the shop with a PIN set:
                                     # 0 with the switch on = nobody can approve a cashier
  audit: tenant.settings.update on the shop (actor = the superadmin) when the value changes,
         payload { before: { manager_pin_required }, after: {…}, changed: ["manager_pin_required"] }
```

- `GET /tenant/settings/` still returns `manager_pin_required` (the POS reads it to show the PIN
  box); `manager_pin_skip` and `options.manager_pin_actions` are gone.
- Shop `PATCH /tenant/settings/` with `manager_pin_required` or `manager_pin_skip` → 403
  `managed_by_support` "Manager PIN is set by MeelMate support." (nothing saved), like
  `paid_bill_print`.
- **No per-action list any more** (user, 2026-10-30: "only the main switch"). Switch on = every
  protected action asks a non-manager for a PIN. `Tenant.manager_pin_skip` stays in the
  database but is ignored; a shop that had unticked actions (2026-10-25 … 2026-10-29) is asked
  again for those.
- `consume_manager_approval(request, action)` returns the acting user (no token needed) when
  the switch is off: `Approval.pin_required(tenant, action)` is false. The audit rows still
  name the acting staff (`approved_by` = themselves), like a manager acting.
- Unchanged: owners/managers never need a PIN; every protected action keeps its reason and
  audit row; the PIN endpoint still issues tokens.

## Set own PIN (owner/manager)
`POST /api/v1/auth/manager-pin/` `{ "pin": "4321", "current_password": "…" }` → `{ pin_set: true }`
- 4–6 digits.
- Must be unique among the shop's managers.
- Throttled 10/min.
- `UserSerializer.has_manager_pin` tells the UI whether a PIN is set.

## Get an approval (any staff, on their own token)
`POST /api/v1/auth/manager-approval/`
```
{ "pin": "4321", "action": "refund",
  "object_type": "Invoice",          // optional — what the token is for
  "object_id": "<invoice uuid>",     // optional, required by bound call sites (below)
  "amount": "250.00",                // optional — max amount approved
  "amount_unit": "money" }           // "money" (default) | "percent"
```
→ `{ approval_token, action, object_type, object_id, amount, amount_unit, approver: { id, name }, expires_in: 120 }`
- Wrong PIN → 403 `invalid_pin`. Bad `amount`/`amount_unit` → 400 `validation_error`.
- Throttled 10/min per IP.
- Audited as `manager_approval.issued` (payload includes the binding).

## Use it
Retry the sensitive call with header `X-Manager-Approval: <approval_token>`.
- Token is **single-use** and expires after **120 s**.
- It is bound to shop, requesting user and action — and to the target/amount it was issued for.
- Without it, a protected endpoint returns **403 `manager_approval_required`**. The client should then open the PIN dialog, obtain a token and retry once.
- **Binding rules** (`consume_manager_approval(request, action, *, object_id=None, amount=None, amount_unit="money")`):
  - Call site passes `object_id` → the token must carry exactly that `object_id`; an unbound token or one for another object → 403 (e.g. a token for bill A is rejected on bill B).
  - Call site passes `amount` → the token's `amount` must exist, use the same `amount_unit` and be ≥ the requested amount (a ₹50 refund token is rejected for ₹5000).
  - A mismatching token is **not** used up (it still works for its real target).
  - Owners/managers acting themselves are still auto-approved (no token, any target/amount).

## Server use
```python
from apps.core.approvals import Approval, consume_manager_approval
approver = consume_manager_approval(request, Approval.REFUND, object_id=inv.id, amount=note.total)
record_audit(action="invoice.refund", actor=request.user, payload={"approved_by": str(approver.id), ...})
```

## Where it is enforced
| Action | Endpoint | When | Binding (required) |
|---|---|---|---|
| `void_line` | `POST /orders/lines/<id>/void/` `{reason}` | Line already fired to kitchen (status ≠ `pending`). Voiding a pending line needs no PIN. | `object_id` = line id |
| `void_line` | `POST /orders/lines/<id>/quantity/` `{quantity, reason}` | **Lowering** qty on a fired line (= partial void). Needs `reason` ≥ 3 chars (400 otherwise). Increases and pending-line changes are free. Audited `order.line.quantity_decrease` {before_quantity, after_quantity, voided_quantity, reason, approved_by}. | `object_id` = line id |
| `void_line` | `POST /orders/<id>/cancel-items/` `{lines, reason}` | Several sent dishes cancelled together (void-line.md). | `object_id` = order id, `amount` = Σ quantity × unit price |
| `remove_bill_items` | `POST /orders/<id>/quick-edit/` when `remove` has rows (quick-bill.md § Edit items on a printed bill; the Counter's PIN box) · `POST /orders/<id>/quick-remove/` (older POS) | Always (non-managers) — items taken off an open bill; reason required. Checked last, so a 403 rolls back. | `object_type` "Invoice", `object_id` = invoice id, `amount` = removed item value Σ round2(qty × unit_price) |
| `cancel_order` | `POST /orders/<id>/cancel/` `{reason}` (reason required, ≥3 chars) | Order has any fired, non-void line | `object_id` = order id |
| `discount` | `POST /billing/invoices/<id>/pricing/` | Discount turned on, type switched, or `discount_value` raised (configured value — see discounts.md). Requires `discount_reason`, else 400. Removing/reducing, reason-only and service-charge changes need no PIN. Rolls back when approval is missing. | `object_id` = invoice id, `amount` = new `discount_value`, `amount_unit` = `percent` / `money` |
| `discount` | `POST /orders/quick-sale/` with `discount` (quick-bill.md § Discount and split pay) | Always when a discount is sent; reason required. Checked after the total check, so a 409 leaves the token unused. | `object_type` "QuickSale", `object_id` = the sale's `client_uuid`, `amount` = `discount.value`, `amount_unit` |
| `discard_invoice` | `POST /billing/invoices/<id>/discard/` | **Printed bills only** (since 2026-10-25): the guest has it (`pre_bill_printed_at` set, a pre-bill slip still on its way, or — since 2026-10-29 — a counter pay-later bill, `pay_later`, printed or not). A bill not printed yet discards freely (fiscal numbers are assigned at close, so no gap either way). Checked after the discard, so a 403 rolls it back. Reason optional; always audited `invoice.discard` (`printed`, `approved_by`). | `object_id` = invoice id |
| `service_charge_remove` | `POST /billing/invoices/<id>/pricing/` | Printed bill (as above) whose service charge is turned off, lowered (same type) or switched to a type that charges less (`billing.controls.service_charge_lowered`). Adding / raising is free. When the same save also needs the `discount` PIN (and the shop asks for it), that one token covers both. | `object_id` = invoice id |
| `refund` | `POST /billing/invoices/<id>/credit-notes/` | Always (non-managers). Checked after the note is computed, so the real total is compared; a 403 rolls the note back. | `object_id` = invoice id, `amount` ≥ credit-note total |
| `reprint` | `POST /billing/invoices/<id>/reprint/`, `POST /billing/credit-notes/<id>/reprint/` | Always (non-managers) | `object_id` = invoice / credit-note id |
| `cash_variance` | `POST /cashdesk/sessions/current/close/` | \|variance\| > threshold (day-close.md) | `object_id` = cash session id (enforced; a token for another session → 403) |
| `open_drawer` | `POST /print-jobs/drawer/open/` `{reason}` | Always (non-managers) — manual "no sale" drawer open; audited `cash_drawer.open` (print-jobs.md) | none (token bound to shop + user + action) |
| `no_charge` | `POST /orders/lines/<id>/discount/` `{discount_type: "nc"}` · `POST /billing/invoices/<id>/no-charge/` | Always (non-managers) — line-discounts.md | `object_id` = line id / invoice id |
| `discount` | `POST /orders/lines/<id>/discount/` (percent / fixed) | Turning on, switching kind, raising value (line-discounts.md) | `object_id` = line id, `amount` = value, `amount_unit` |

## Receipt original vs DUPLICATE
Details in receipt.md. `GET …/receipt/` is read-only (previews never claim). The web Print button
calls `POST …/receipt/print/`, which atomically claims the clean original once (`meta.claimed`);
once the original is issued (claimed, printed by the agent, or reprinted) every copy says DUPLICATE
and a real print goes through `POST …/reprint/` (`Approval.REPRINT` bound to the invoice).

## Frontend
- `web/src/lib/managerApproval.ts` → `withManagerApproval(action, (headers) => api(..., { headers }), { objectType, objectId, amount, amountUnit, description, title, client })`.
  - Runs the call. On 403 `manager_approval_required` it opens the PIN keypad (`components/pos/ManagerPinDialog.tsx`), gets a token **bound to `objectType`/`objectId`/`amount`**, and retries once with `X-Manager-Approval`.
  - The 403 carries `error.details.action` (the action the server needs, set by `consume_manager_approval`). When it is not the action the call site asked for (a pricing save that lowers the service charge but adds no discount → `service_charge_remove`), the keypad asks for that action bound to the same object, without the amount (`lib/approvalBinding.ts#approvalForRetry`).
  - Call sites: ticket page (void, quantity decrease, cancel, discount / service charge, discard of a printed bill), `components/pos/LineDiscountSheet.tsx` (item discount → `discount`, NC → `no_charge`, bound to the order line), `components/pos/BillNoChargeButton.tsx` (whole-bill NC → `no_charge`, bound to the invoice), `components/bills/BillHistory.tsx` (reprint), `components/bills/RefundSheet.tsx` (refund; amount = remaining for full, typed amount, or item estimate ceil + ₹1 capped at remaining), receipt page (Print: original → `POST …/receipt/print/`; duplicate → `/reprint/`), day close (`cash_variance`, object = cash session).
  - `isApprovalCancelled(err)` is true when the user closed the keypad.
  - **PIN typed on the screen** (2026-10-30, Counter → **Edit items**): no keypad popup. The
    screen has a "Manager PIN" box; on save it calls `requestManagerApproval(action, pin, "pos",
    binding)` itself, then sends the call with the token. `withManagerApproval` still wraps
    the call, so a server that asks anyway (the switch changed meanwhile) opens the keypad.
  - Works for POS and Admin (client picked from the URL, or `opts.client`).
- Quantity "−" on a fired line opens a reason sheet (`VOID_REASONS`) then the PIN pad; it is online-only (the offline outbox cannot carry an approval).
- Set PIN: Account page (`/admin/account`, `/pos/account`) → `components/ManagerPinSettings.tsx`. The Staff page shows "PIN set" for owners/managers.
- Shop switch: Superadmin → shop → **Manager PIN** tab (`components/admin/OpsManagerPin.tsx`).
  Shop Admin has no Manager PIN panel since 2026-10-30.
- Preset reasons: `components/pos/ReasonSheet.tsx` (`VOID_REASONS`, `CANCEL_REASONS`, `DISCOUNT_REASONS`, `CASH_REASONS`). The discount panel shows `DISCOUNT_REASONS` as chips + free text.
