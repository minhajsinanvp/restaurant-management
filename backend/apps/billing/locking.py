"""Invoice row locks + immutability errors — see docs/v2/types/billing.md (Locking).

Every money mutation (payment, close, discard, credit note, reprint) re-reads the invoice
with ``select_for_update`` inside its transaction and re-checks status there, so two
devices tapping at once cannot overpay, double-close or deduct stock twice.
"""
from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response

from apps.billing.models import Invoice
from apps.core.exceptions import error_envelope
from apps.core.models import Tenant


class InvoiceNotOpen(ValueError):
    """Mutation attempted on a CLOSED / VOID invoice → HTTP 409."""

    def __init__(self, invoice_status: str, message: str | None = None):
        self.invoice_status = invoice_status
        self.code = "invoice_closed" if invoice_status == Invoice.Status.CLOSED else "invoice_void"
        if message is None:
            message = (
                "This bill is already closed and cannot be changed. "
                "Use a credit note / refund instead."
                if invoice_status == Invoice.Status.CLOSED
                else "This bill was discarded (void) and cannot be changed."
            )
        super().__init__(message)


class InvoiceNotClosed(ValueError):
    """Action needs a CLOSED invoice (credit note, reprint) → HTTP 409."""

    code = "invoice_not_closed"

    def __init__(self, message: str = "Only a closed bill can be used for this action."):
        super().__init__(message)


class IdempotencyConflict(ValueError):
    code = "idempotency_conflict"


def lock_invoice(tenant: Tenant, invoice_id) -> Invoice:
    """Re-read the invoice with a row lock. Caller must be inside ``transaction.atomic``."""
    return Invoice.objects.select_for_update().get(pk=invoice_id, tenant=tenant)


def assert_open(invoice: Invoice) -> None:
    if invoice.status != Invoice.Status.OPEN:
        raise InvoiceNotOpen(invoice.status)


def conflict_response(exc: Exception, request_id: str | None) -> Response:
    """409 envelope for InvoiceNotOpen / InvoiceNotClosed / IdempotencyConflict."""
    details = None
    if isinstance(exc, InvoiceNotOpen):
        details = {"invoice_status": exc.invoice_status}
    return Response(
        error_envelope(
            code=getattr(exc, "code", "conflict"),
            message=str(exc),
            details=details,
            request_id=request_id,
        ),
        status=status.HTTP_409_CONFLICT,
    )
