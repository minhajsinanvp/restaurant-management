"""Manager approval for sensitive floor actions (void, discount, refund, reprint …).

Contract: docs/v2/types/manager-approval.md.

Flow: a cashier/waiter asks a manager to type their PIN on the device →
``POST /auth/manager-approval/`` returns a short-lived, single-use approval token →
the client retries the sensitive call with header ``X-Manager-Approval: <token>`` →
the view calls ``consume_manager_approval(request, action)``.

An owner/manager acting themselves is approved without a PIN.
"""
from __future__ import annotations

import re
import uuid

from django.contrib.auth.hashers import check_password, make_password
from django.core import signing
from django.core.cache import cache

from apps.core.api_errors import ManagerApprovalRequired
from apps.core.models import Tenant, User
from apps.core.roles import MANAGERS

APPROVAL_HEADER = "HTTP_X_MANAGER_APPROVAL"
APPROVAL_TTL_SECONDS = 120
_SALT = "meelmate.manager-approval"
_PIN_RE = re.compile(r"^\d{4,6}$")


class Approval:
    """Action keys. A token approves exactly one action, once."""

    VOID_LINE = "void_line"
    CANCEL_ORDER = "cancel_order"
    DISCOUNT = "discount"
    SERVICE_CHARGE_REMOVE = "service_charge_remove"
    DISCARD_INVOICE = "discard_invoice"
    REFUND = "refund"
    REPRINT = "reprint"
    NO_CHARGE = "no_charge"
    PRICE_OVERRIDE = "price_override"
    CASH_VARIANCE = "cash_variance"

    ALL = frozenset(
        {
            VOID_LINE,
            CANCEL_ORDER,
            DISCOUNT,
            SERVICE_CHARGE_REMOVE,
            DISCARD_INVOICE,
            REFUND,
            REPRINT,
            NO_CHARGE,
            PRICE_OVERRIDE,
            CASH_VARIANCE,
        }
    )


def _managers(tenant: Tenant):
    return User.objects.filter(tenant=tenant, is_active=True, role__in=MANAGERS).exclude(
        manager_pin=""
    )


def set_manager_pin(*, user: User, pin: str) -> None:
    if user.role not in MANAGERS:
        raise ValueError("Only owners and managers can set an approval PIN")
    pin = (pin or "").strip()
    if not _PIN_RE.match(pin):
        raise ValueError("PIN must be 4 to 6 digits")
    for other in _managers(user.tenant).exclude(pk=user.pk):
        if check_password(pin, other.manager_pin):
            raise ValueError("Another manager already uses this PIN; choose a different one")
    user.manager_pin = make_password(pin)
    user.save(update_fields=["manager_pin"])


def find_approver(*, tenant: Tenant, pin: str) -> User | None:
    pin = (pin or "").strip()
    if not _PIN_RE.match(pin):
        return None
    for manager in _managers(tenant):
        if check_password(pin, manager.manager_pin):
            return manager
    return None


def issue_approval(*, tenant: Tenant, approver: User, action: str, requested_by: User) -> str:
    if action not in Approval.ALL:
        raise ValueError(f"Unknown approval action {action!r}")
    jti = uuid.uuid4().hex
    cache.set(f"mm:approval:{jti}", 1, APPROVAL_TTL_SECONDS)
    return signing.dumps(
        {
            "t": str(tenant.id),
            "a": str(approver.id),
            "r": str(requested_by.id),
            "act": action,
            "jti": jti,
        },
        salt=_SALT,
    )


def consume_manager_approval(request, action: str) -> User:
    """
    Return the approving manager for ``action`` or raise ``ManagerApprovalRequired`` (403,
    code ``manager_approval_required``). Owners/managers approve themselves. Tokens are
    single-use and bound to shop, requesting user and action.
    """
    user = request.user
    if getattr(user, "role", None) in MANAGERS:
        return user
    raw = (request.META.get(APPROVAL_HEADER) or "").strip()
    if not raw:
        raise ManagerApprovalRequired()
    try:
        data = signing.loads(raw, salt=_SALT, max_age=APPROVAL_TTL_SECONDS)
    except signing.BadSignature:
        raise ManagerApprovalRequired("Manager approval expired or invalid; ask again.")
    tenant = getattr(request, "tenant", None)
    if (
        tenant is None
        or data.get("t") != str(tenant.id)
        or data.get("r") != str(user.id)
        or data.get("act") != action
    ):
        raise ManagerApprovalRequired("Manager approval does not match this action.")
    if not cache.delete(f"mm:approval:{data.get('jti')}"):
        raise ManagerApprovalRequired("Manager approval already used; ask again.")
    approver = User.objects.filter(
        pk=data.get("a"), tenant=tenant, is_active=True, role__in=MANAGERS
    ).first()
    if approver is None:
        raise ManagerApprovalRequired("Approving manager is no longer active.")
    return approver
