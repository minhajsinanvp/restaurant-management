"""Shop role rules for POS billing (bill / pay / close)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response

from apps.core.exceptions import error_envelope
from apps.core.models import Tenant, User

WAITER_BILL_DENIED_MESSAGE = (
    "Waiters are not allowed to create or close bills for this shop. "
    "Ask a cashier or manager, or enable “Waiters can create bills” in Admin → Staff."
)


def user_can_create_bills(user: User | None, tenant: Tenant | None) -> bool:
    """
    Waiters may create/pay/close bills when tenant.waiters_can_bill is True (default).
    Other authenticated shop roles are always allowed (subject to plan features elsewhere).
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if tenant is None:
        return False
    if getattr(user, "role", None) != User.Role.WAITER:
        return True
    return bool(getattr(tenant, "waiters_can_bill", True))


def bill_permission_denied_response(request) -> Response | None:
    """Return 403 Response if the caller cannot bill; else None."""
    tenant = getattr(request, "tenant", None)
    rid = getattr(request, "request_id", None)
    if user_can_create_bills(getattr(request, "user", None), tenant):
        return None
    return Response(
        error_envelope(
            code="bill_forbidden",
            message=WAITER_BILL_DENIED_MESSAGE,
            request_id=rid,
        ),
        status=status.HTTP_403_FORBIDDEN,
    )
