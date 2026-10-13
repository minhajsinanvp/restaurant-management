# Manager approval (PIN)

Sensitive floor actions need an owner/manager. Owners/managers acting themselves are auto-approved; anyone else needs a manager to type their PIN on the device.

Code: `backend/apps/core/approvals.py`.

## Actions (`Approval.*`)
`void_line` · `cancel_order` · `discount` · `service_charge_remove` · `discard_invoice` · `refund` · `reprint` · `no_charge` · `price_override` · `cash_variance`

## Set own PIN (owner/manager)
`POST /api/v1/auth/manager-pin/` `{ "pin": "4321", "current_password": "…" }` → `{ pin_set: true }`
- 4–6 digits.
- Must be unique among the shop's managers.
- Throttled 10/min.
- `UserSerializer.has_manager_pin` tells the UI whether a PIN is set.

## Get an approval (any staff, on their own token)
`POST /api/v1/auth/manager-approval/` `{ "pin": "4321", "action": "refund" }`
→ `{ approval_token, action, approver: { id, name }, expires_in: 120 }`
- Wrong PIN → 403 `invalid_pin`.
- Throttled 10/min per IP.
- Audited as `manager_approval.issued`.

## Use it
Retry the sensitive call with header `X-Manager-Approval: <approval_token>`.
- Token is **single-use** and expires after **120 s**.
- It is bound to shop, requesting user and action.
- Without it, a protected endpoint returns **403 `manager_approval_required`**. The client should then open the PIN dialog, obtain a token and retry once.

## Server use
```python
from apps.core.approvals import Approval, consume_manager_approval
approver = consume_manager_approval(request, Approval.REFUND)  # raises 403 if missing/invalid
record_audit(action="invoice.refund", actor=request.user, payload={"approved_by": str(approver.id), ...})
```
