"""Who took an order / bill / payment — docs/v2/types/staff-sales.md.

``acting_staff(request)`` is the user recorded on ``Order.taken_by``, ``Invoice.taken_by``
and ``Payment.received_by``; ``parse_taken_by`` / ``filter_taken_by`` back the
``?taken_by=<uuid>|me|none`` filter on ``GET /orders/`` and ``GET /billing/invoices/``.
"""
from __future__ import annotations

from uuid import UUID

from apps.core.models import Tenant, User

#: ``?taken_by=none`` — rows with nobody recorded (made before staff-sales).
TAKEN_BY_NONE = "none"
TAKEN_BY_ME = "me"
TAKEN_BY_ERROR = "taken_by must be a staff id, me or none"


def acting_staff(request) -> User | None:
    """The signed-in member of ``request.tenant``, else ``None`` (anonymous, print agent,
    a user of another shop). Only this value is ever recorded as the person."""
    user = getattr(request, "user", None)
    if not isinstance(user, User) or not user.is_authenticated:
        return None
    tenant = getattr(request, "tenant", None)
    if tenant is not None and user.tenant_id != tenant.id:
        return None
    return user


def staff_for_tenant(tenant: Tenant, user: User | None) -> User | None:
    """Service guard: ``None`` stays ``None``; a user of another shop is refused."""
    if user is None:
        return None
    if not isinstance(user, User) or user.tenant_id != tenant.id:
        raise ValueError("Staff tenant mismatch")
    return user


def parse_taken_by(raw: str | None, *, request) -> UUID | str | None:
    """``None`` = no filter, ``TAKEN_BY_NONE`` = not recorded, else a user id (``me`` = the
    caller). Raises ``ValueError(TAKEN_BY_ERROR)`` on anything else."""
    value = (raw or "").strip()
    if not value:
        return None
    lowered = value.lower()
    if lowered == TAKEN_BY_NONE:
        return TAKEN_BY_NONE
    if lowered == TAKEN_BY_ME:
        me = acting_staff(request)
        if me is None:
            raise ValueError(TAKEN_BY_ERROR)
        return me.id
    try:
        return UUID(value)
    except ValueError:
        raise ValueError(TAKEN_BY_ERROR) from None


def filter_taken_by(qs, value: UUID | str | None, *, field: str = "taken_by"):
    """Apply a parsed ``taken_by`` value to a queryset with that FK."""
    if value is None:
        return qs
    if value == TAKEN_BY_NONE:
        return qs.filter(**{f"{field}__isnull": True})
    return qs.filter(**{f"{field}_id": value})
