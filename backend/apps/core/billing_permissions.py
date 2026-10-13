"""Shop role rules for POS billing (bill / pay / close)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response

from apps.core.exceptions import error_envelope
from apps.core.models import Tenant, User
from apps.core.roles import Cap, role_has

WAITER_BILL_DENIED_MESSAGE = (
    "Waiters are not allowed to create or close bills for this shop. "
    "Ask a cashier or manager, or enable “Waiters can create bills” in Admin → Staff."
)


def user_can_create_bills(user: User | None, tenant: Tenant | None) -> bool:
    """
    Billing rights come from ``roles.ROLE_MATRIX[Cap.BILLING_WRITE]`` (owner, manager,
    cashier, waiter). Waiters are further gated by ``tenant.waiters_can_bill``.
    Kitchen / staff roles, the print agent and users of another shop never bill.
    """
    if not isinstance(user, User) or not user.is_authenticated or not user.is_active:
        return False
    if tenant is None or user.tenant_id != tenant.id:
        return False
    if not role_has(user.role, Cap.BILLING_WRITE):
        return False
    if user.role == User.Role.WAITER:
        return bool(getattr(tenant, "waiters_can_bill", True))
    return True


def bill_permission_denied_response(request) -> Response | None:
    """Return 403 Response if the caller cannot bill; else None."""
    tenant = getattr(request, "tenant", None)
    rid = getattr(request, "request_id", None)
    user = getattr(request, "user", None)
    if user_can_create_bills(user, tenant):
        return None
    message = WAITER_BILL_DENIED_MESSAGE
    if not isinstance(user, User) or user.role != User.Role.WAITER:
        message = "Your role is not allowed to create or close bills."
    return Response(
        error_envelope(
            code="bill_forbidden",
            message=message,
            request_id=rid,
        ),
        status=status.HTTP_403_FORBIDDEN,
    )
