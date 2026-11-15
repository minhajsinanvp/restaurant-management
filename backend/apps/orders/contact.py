"""Parcel contact (takeaway-tokens.md § Parcel contact): the customer's name and phone on an
order, so staff can call when the parcel is ready. Optional; printed under the token.

Personal data: the values live on the order only — never in reports, exports or audit payloads
(the audit row says only whether a name / phone is set)."""
from __future__ import annotations

import re

from django.db import transaction
from rest_framework import serializers

from apps.core.models import Tenant
from apps.orders.models import Order

PARCEL_NAME_MAX = 64
PARCEL_PHONE_MIN_DIGITS = 5
PARCEL_PHONE_MAX_DIGITS = 15
PHONE_MESSAGE = (
    f"Enter a phone number ({PARCEL_PHONE_MIN_DIGITS} to {PARCEL_PHONE_MAX_DIGITS} digits)."
)
NAME_MESSAGE = f"Name can be at most {PARCEL_NAME_MAX} characters."

# Digits, with an optional leading "+" and single spaces / dashes between digit groups.
_PHONE_RE = re.compile(r"^\+?\d+(?:[ -]\d+)*$")


def clean_parcel_name(raw) -> str:
    """Spaces squeezed and trimmed; "" stays "". Raises ``ValueError`` when too long."""
    name = " ".join(str(raw or "").split())
    if len(name) > PARCEL_NAME_MAX:
        raise ValueError(NAME_MESSAGE)
    return name


def clean_parcel_phone(raw) -> str:
    """"" or a phone as typed (spaces squeezed). Raises ``ValueError`` when it is not 5..15
    digits with an optional leading "+" and spaces / dashes between groups."""
    phone = " ".join(str(raw or "").split())
    if not phone:
        return ""
    digits = sum(ch.isdigit() for ch in phone)
    if (
        not _PHONE_RE.match(phone)
        or digits < PARCEL_PHONE_MIN_DIGITS
        or digits > PARCEL_PHONE_MAX_DIGITS
    ):
        raise ValueError(PHONE_MESSAGE)
    return phone


class ParcelContactFields(serializers.Serializer):
    """``parcel_name`` / ``parcel_phone``: optional, "" when not sent. Mixed into the order
    create and quick-sale bodies; the contact endpoint uses it as is."""

    parcel_name = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, default="", trim_whitespace=False
    )
    parcel_phone = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, default="", trim_whitespace=False
    )

    def validate_parcel_name(self, value):
        try:
            return clean_parcel_name(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_parcel_phone(self, value):
        try:
            return clean_parcel_phone(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


class OrderClosed(Exception):
    """409 ``order_closed``: the order is paid, cancelled or merged."""


def order_takes_contact(tenant: Tenant, order: Order) -> bool:
    """Open order, or a billed one whose bill is still open (pay later)."""
    if order.status in Order.ACTIVE_STATUSES:
        return True
    if order.status != Order.Status.BILLED:
        return False
    from apps.orders.services import _open_invoice_ids

    return bool(_open_invoice_ids(tenant, order.id))


@transaction.atomic
def set_order_contact(
    *,
    tenant: Tenant,
    order: Order,
    parcel_name: str,
    parcel_phone: str,
    actor=None,
    request_id: str = "",
) -> Order:
    """``POST /orders/<id>/contact/``: set or clear both fields (already cleaned). No change →
    no save and no audit row."""
    if order.tenant_id != tenant.id:
        raise ValueError("Order tenant mismatch")
    order = Order.objects.select_for_update().get(pk=order.pk, tenant=tenant)
    if not order_takes_contact(tenant, order):
        raise OrderClosed(
            f"{order.number} is {order.get_status_display().lower()} — "
            "the customer's name and phone can't be changed."
        )
    if order.parcel_name == parcel_name and order.parcel_phone == parcel_phone:
        return order
    order.parcel_name = parcel_name
    order.parcel_phone = parcel_phone
    order.save(update_fields=["parcel_name", "parcel_phone", "updated_at"])

    from apps.audit.services import record_audit

    record_audit(
        action="order.contact.update",
        tenant=tenant,
        actor=actor,
        object_type="Order",
        object_id=str(order.id),
        request_id=request_id or "",
        payload={
            "number": order.number,
            "has_name": bool(parcel_name),
            "has_phone": bool(parcel_phone),
        },
    )
    return order


def contact_payload(order: Order | None) -> dict:
    """``parcel_name`` / ``parcel_phone`` for print and receipt payloads ("" when none)."""
    if order is None:
        return {"parcel_name": "", "parcel_phone": ""}
    return {
        "parcel_name": order.parcel_name or "",
        "parcel_phone": order.parcel_phone or "",
    }
