"""Manager approval for sensitive floor actions (void, discount, refund, reprint …).

Contract: docs/v2/types/manager-approval.md.

Flow: a cashier/waiter asks a manager to type their PIN on the device →
``POST /auth/manager-approval/`` returns a short-lived, single-use approval token →
the client retries the sensitive call with header ``X-Manager-Approval: <token>`` →
the view calls ``consume_manager_approval(request, action, object_id=..., amount=...)``.

A token may be bound to a target (``object_type``/``object_id``) and a ceiling
(``amount`` + ``amount_unit``). A call site that passes ``object_id`` rejects tokens bound
to anything else (or unbound); one that passes ``amount`` rejects tokens whose approved
amount is missing, lower, or in a different unit.

An owner/manager acting themselves is approved without a PIN, and so is anyone when the shop
turned the PIN off for that action (manager-approval.md § Shop setting).
"""
from __future__ import annotations

import re
import uuid
from decimal import Decimal, InvalidOperation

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
    OPEN_DRAWER = "open_drawer"  # manual "no sale" cash drawer open (print-jobs.md)
    # Items taken off a printed, unpaid bill (quick-bill.md § Remove items from a printed bill).
    REMOVE_BILL_ITEMS = "remove_bill_items"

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
            OPEN_DRAWER,
            REMOVE_BILL_ITEMS,
        }
    )

    # Actions a shop can stop asking the PIN for (manager-approval.md § Shop setting), in the
    # order Admin → Shop profile lists them: (value, label, help).
    CONFIGURABLE = (
        (
            REMOVE_BILL_ITEMS,
            "Remove items from a printed bill",
            "Taking items off a bill the guest already has, before it is paid.",
        ),
        (
            DISCARD_INVOICE,
            "Throw away a printed bill",
            "On a ticket: discarding an unpaid bill the guest already has, to change it. "
            "A bill not printed yet is free.",
        ),
        (
            SERVICE_CHARGE_REMOVE,
            "Remove or lower the service charge",
            "On a bill the guest already has (printed, not paid yet).",
        ),
        (
            VOID_LINE,
            "Remove an item the kitchen already got",
            "On a ticket: voiding an item, or lowering its quantity, after it went to the kitchen.",
        ),
        (
            CANCEL_ORDER,
            "Cancel an order the kitchen already got",
            "Cancelling a whole ticket after something went to the kitchen.",
        ),
        (DISCOUNT, "Give a discount", "A bill or item discount, or making one bigger."),
        (NO_CHARGE, "No charge", "Making an item or a whole bill free."),
        (REFUND, "Refund a paid bill", "A credit note: money back or a correction after payment."),
        (REPRINT, "Reprint a paid bill", "Printing a bill again; it prints as DUPLICATE."),
        (OPEN_DRAWER, "Open the cash drawer without a sale", "The No sale button."),
        (
            CASH_VARIANCE,
            "Cash difference at day close",
            "When the counted cash is off by more than the limit.",
        ),
    )
    CONFIGURABLE_VALUES = tuple(value for value, _label, _help in CONFIGURABLE)

    @staticmethod
    def pin_required(tenant: Tenant | None, action: str) -> bool:
        """Does this shop ask a non-manager for a PIN for ``action``? Off when the shop's
        switch is off or the action is in its skip list."""
        if tenant is None:
            return True
        if not getattr(tenant, "manager_pin_required", True):
            return False
        return action not in (getattr(tenant, "manager_pin_skip", None) or [])


def clean_pin_skip(value) -> list[str]:
    """``manager_pin_skip`` from a PATCH: a list of ``Approval.CONFIGURABLE_VALUES``, returned
    de-duplicated in that order. ``ValueError`` otherwise."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError("manager_pin_skip must be a list of action names")
    unknown = sorted(set(value) - set(Approval.CONFIGURABLE_VALUES))
    if unknown:
        raise ValueError(
            f"manager_pin_skip: unknown action {unknown[0]!r}; use: "
            + ", ".join(Approval.CONFIGURABLE_VALUES)
        )
    return [v for v in Approval.CONFIGURABLE_VALUES if v in value]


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


AMOUNT_UNITS = frozenset({"money", "percent"})


def parse_approval_amount(value) -> Decimal | None:
    """``None``/blank → ``None``; otherwise a non-negative Decimal or ``ValueError``."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError("amount must be a number")
    if not amount.is_finite() or amount < 0:
        raise ValueError("amount must be ≥ 0")
    return amount


def issue_approval(
    *,
    tenant: Tenant,
    approver: User,
    action: str,
    requested_by: User,
    object_type: str = "",
    object_id: str = "",
    amount: Decimal | None = None,
    amount_unit: str = "money",
) -> str:
    if action not in Approval.ALL:
        raise ValueError(f"Unknown approval action {action!r}")
    amount_unit = amount_unit or "money"
    if amount_unit not in AMOUNT_UNITS:
        raise ValueError("amount_unit must be money or percent")
    jti = uuid.uuid4().hex
    cache.set(f"mm:approval:{jti}", 1, APPROVAL_TTL_SECONDS)
    data = {
        "t": str(tenant.id),
        "a": str(approver.id),
        "r": str(requested_by.id),
        "act": action,
        "jti": jti,
    }
    if object_id:
        data["ot"] = str(object_type or "")[:64]
        data["oid"] = str(object_id)[:64]
    if amount is not None:
        data["amt"] = str(amount)
        data["unit"] = amount_unit
    return signing.dumps(data, salt=_SALT)


def consume_manager_approval(
    request,
    action: str,
    *,
    object_id=None,
    amount=None,
    amount_unit: str = "money",
) -> User:
    """
    Return the approving manager for ``action`` or raise ``ManagerApprovalRequired`` (403,
    code ``manager_approval_required``). Owners/managers approve themselves. Tokens are
    single-use and bound to shop, requesting user and action.

    ``object_id``: the token must be bound to exactly this target (unbound tokens fail).
    ``amount``: the token's approved amount (same ``amount_unit``) must be ≥ this.
    A mismatching token is rejected without being used up.

    A shop that doesn't ask for ``action`` (``Approval.pin_required``) approves the acting
    user too, without a token.
    """
    user = request.user
    if getattr(user, "role", None) in MANAGERS:
        return user
    if not Approval.pin_required(getattr(request, "tenant", None), action):
        return user
    raw = (request.META.get(APPROVAL_HEADER) or "").strip()
    if not raw:
        raise ManagerApprovalRequired(action=action)
    try:
        data = signing.loads(raw, salt=_SALT, max_age=APPROVAL_TTL_SECONDS)
    except signing.BadSignature:
        raise ManagerApprovalRequired(
            "Manager approval expired or invalid; ask again.", action=action
        )
    tenant = getattr(request, "tenant", None)
    if (
        tenant is None
        or data.get("t") != str(tenant.id)
        or data.get("r") != str(user.id)
        or data.get("act") != action
    ):
        raise ManagerApprovalRequired("Manager approval does not match this action.", action=action)
    if object_id is not None and data.get("oid") != str(object_id):
        raise ManagerApprovalRequired(
            "Manager approval was given for a different item; ask again.", action=action
        )
    if amount is not None:
        try:
            approved = Decimal(data["amt"])
        except (KeyError, InvalidOperation, TypeError):
            raise ManagerApprovalRequired(
                "Manager approval has no approved amount; ask again.", action=action
            )
        if data.get("unit", "money") != (amount_unit or "money") or approved < Decimal(
            str(amount)
        ):
            raise ManagerApprovalRequired(
                "Manager approval does not cover this amount; ask again.", action=action
            )
    if not cache.delete(f"mm:approval:{data.get('jti')}"):
        raise ManagerApprovalRequired("Manager approval already used; ask again.", action=action)
    approver = User.objects.filter(
        pk=data.get("a"), tenant=tenant, is_active=True, role__in=MANAGERS
    ).first()
    if approver is None:
        raise ManagerApprovalRequired("Approving manager is no longer active.", action=action)
    return approver
