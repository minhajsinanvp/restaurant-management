"""Billing controls: manager approval + audit trail for money actions.

Kept out of ``services.py`` so the money engine stays focused. Views call these after a
service succeeds. Contract: docs/v2/types/manager-approval.md, docs/v2/types/audit.md.
"""
from __future__ import annotations

from decimal import Decimal

from rest_framework.exceptions import ValidationError

from apps.audit.services import record_audit
from apps.billing.models import Invoice, Payment
from apps.core.approvals import Approval, consume_manager_approval

_PRICING_FIELDS = (
    "discount_type",
    "discount_value",
    "discount_amount",
    "discount_reason",
    "service_charge_type",
    "service_charge_value",
    "service_charge_amount",
    "total",
)


def pricing_snapshot(invoice: Invoice) -> dict:
    return {f: str(getattr(invoice, f, "")) for f in _PRICING_FIELDS}


def _actor(request):
    user = getattr(request, "user", None)
    return user if user is not None and user.is_authenticated else None


def guard_and_audit_pricing(request, invoice: Invoice, before: dict) -> None:
    """
    Call inside the same transaction as ``set_invoice_pricing``.

    A discount that is added or increased (by computed amount) needs a reason and
    ``Approval.DISCOUNT`` — raising here rolls the change back. Removing/reducing a
    discount or removing service charge needs no approval. Every change is audited.
    """
    after = pricing_snapshot(invoice)
    if after == before:
        return
    approver = None
    if Decimal(after["discount_amount"] or "0") > Decimal(before["discount_amount"] or "0"):
        if not (invoice.discount_reason or "").strip():
            raise ValidationError({"discount_reason": ["A reason is required for a discount."]})
        approver = consume_manager_approval(request, Approval.DISCOUNT)
    changed = [f for f in _PRICING_FIELDS if before.get(f) != after.get(f)]
    record_audit(
        action="invoice.pricing",
        tenant=invoice.tenant,
        actor=_actor(request),
        object_type="Invoice",
        object_id=str(invoice.id),
        request_id=getattr(request, "request_id", "") or "",
        payload={
            "number": invoice.number,
            "changed": changed,
            "before": {f: before[f] for f in changed},
            "after": {f: after[f] for f in changed},
            "approved_by": str(approver.id) if approver else "",
        },
    )


def audit_payment(request, invoice: Invoice, payment: Payment | None) -> None:
    if payment is None:
        return
    record_audit(
        action="invoice.payment",
        tenant=invoice.tenant,
        actor=_actor(request),
        object_type="Payment",
        object_id=str(payment.id),
        request_id=getattr(request, "request_id", "") or "",
        payload={
            "invoice_id": str(invoice.id),
            "number": invoice.number,
            "method": payment.method,
            "amount": str(payment.amount),
            "tip_amount": str(getattr(payment, "tip_amount", "0")),
            "reference": payment.reference or "",
        },
    )


def audit_close(request, invoice: Invoice | None) -> None:
    if invoice is None:
        return
    record_audit(
        action="invoice.close",
        tenant=invoice.tenant,
        actor=_actor(request),
        object_type="Invoice",
        object_id=str(invoice.id),
        request_id=getattr(request, "request_id", "") or "",
        payload={
            "number": invoice.number,
            "total": str(invoice.total),
            "tax_amount": str(invoice.tax_amount),
            "discount_amount": str(invoice.discount_amount),
        },
    )
