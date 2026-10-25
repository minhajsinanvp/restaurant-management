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


def discount_needs_approval(before: dict, after: dict) -> bool:
    """
    Approval follows the *configured* discount, not the amount it computes to today
    (discounts.md):

    * switching to a different non-``none`` discount type (none→fixed, fixed→percent …), or
    * raising ``discount_value`` within the same type

    needs ``Approval.DISCOUNT`` for the new configured value. Removing or lowering a
    discount, or changing only the reason, is free. A fixed discount is approved for its
    full value even when it exceeds the current bill; a percent approval approves the
    percentage (its amount grows with the bill by design).
    """
    new_type = after.get("discount_type") or "none"
    if new_type == Invoice.ChargeType.NONE:
        return False
    old_type = before.get("discount_type") or "none"
    if new_type != old_type:
        return True
    return Decimal(after.get("discount_value") or "0") > Decimal(before.get("discount_value") or "0")


def service_charge_lowered(before: dict, after: dict) -> bool:
    """The service charge comes off or goes down: turned off, a lower value of the same type,
    or another type that charges less now (manager-approval.md § Where it is enforced)."""
    old_type = before.get("service_charge_type") or "none"
    if old_type == Invoice.ChargeType.NONE:
        return False
    new_type = after.get("service_charge_type") or "none"
    if new_type == Invoice.ChargeType.NONE:
        return True
    if new_type == old_type:
        return Decimal(after.get("service_charge_value") or "0") < Decimal(
            before.get("service_charge_value") or "0"
        )
    return Decimal(after.get("service_charge_amount") or "0") < Decimal(
        before.get("service_charge_amount") or "0"
    )


def guard_and_audit_pricing(
    request, invoice: Invoice, before: dict, *, approval_object_id=None
) -> None:
    """
    Call inside the same transaction as ``set_invoice_pricing``.

    A discount that is added, switched to another type or whose configured value goes up
    needs a reason and ``Approval.DISCOUNT`` bound to this invoice and covering the new
    ``discount_value`` (unit ``percent`` for percent discounts, ``money`` for fixed) —
    raising here rolls the change back. A lower service charge on a printed bill needs
    ``Approval.SERVICE_CHARGE_REMOVE`` (bound to the invoice) unless the discount PIN of the
    same save already covers it. Every change is audited; approved changes record
    ``approved_discount`` {type, value, approved_by}. ``approval_object_id``: what the token
    is bound to when it isn't the invoice (a quick sale's ``client_uuid``: the bill did not
    exist when the manager typed the PIN — quick-bill.md § Discount and split pay).
    """
    after = pricing_snapshot(invoice)
    if after == before:
        return
    approver = None
    needs_discount = discount_needs_approval(before, after)
    if needs_discount:
        if not (invoice.discount_reason or "").strip():
            raise ValidationError({"discount_reason": ["A reason is required for a discount."]})
        is_percent = invoice.discount_type == Invoice.ChargeType.PERCENT
        approver = consume_manager_approval(
            request,
            Approval.DISCOUNT,
            object_id=approval_object_id or invoice.id,
            amount=invoice.discount_value,
            amount_unit="percent" if is_percent else "money",
        )
    # Lowering the service charge on a bill the guest already has: Approval.SERVICE_CHARGE_REMOVE
    # — unless a discount PIN was asked for this same save (one PIN per save covers both).
    tenant = getattr(request, "tenant", None) or invoice.tenant
    if (
        invoice.pre_bill_printed_at
        and service_charge_lowered(before, after)
        and not (needs_discount and Approval.pin_required(tenant, Approval.DISCOUNT))
    ):
        approver = consume_manager_approval(
            request, Approval.SERVICE_CHARGE_REMOVE, object_id=approval_object_id or invoice.id
        )
    changed = [f for f in _PRICING_FIELDS if before.get(f) != after.get(f)]
    payload = {
        "number": invoice.number,
        "changed": changed,
        "before": {f: before[f] for f in changed},
        "after": {f: after[f] for f in changed},
        "approved_by": str(approver.id) if approver else "",
    }
    if approver is not None:
        payload["approved_discount"] = {
            "type": invoice.discount_type,
            "value": str(invoice.discount_value),
            "approved_by": str(approver.id),
        }
    record_audit(
        action="invoice.pricing",
        tenant=invoice.tenant,
        actor=_actor(request),
        object_type="Invoice",
        object_id=str(invoice.id),
        request_id=getattr(request, "request_id", "") or "",
        payload=payload,
    )


RECEIPT_ORIGINAL_ACTION = "invoice.receipt_original"


def receipt_original_issued(invoice: Invoice) -> bool:
    """
    Read-only: has the clean ORIGINAL of this bill already been issued? (no migration)

    Open bills are pre-bills (never). For a CLOSED bill: ``reprint_count > 0``; or an
    agent printed / holds the original (a BILL job ``printed``, or the original job
    ``printing`` / claimed-then-timed-out — print-jobs.md § BILL payload); or an earlier
    ``POST …/receipt/print/`` claimed it (audit marker ``invoice.receipt_original``).
    A ``pending`` or unclaimed ``failed`` agent job does not count.
    """
    if invoice.status != Invoice.Status.CLOSED:
        return False
    if invoice.reprint_count > 0:
        return True
    from apps.audit.models import AuditLog
    from apps.printjobs.services import agent_issued_bill_original

    if agent_issued_bill_original(tenant_id=invoice.tenant_id, invoice_id=invoice.id):
        return True
    return AuditLog.objects.filter(
        tenant_id=invoice.tenant_id,
        action=RECEIPT_ORIGINAL_ACTION,
        object_type="Invoice",
        object_id=str(invoice.id),
    ).exists()


def claim_receipt_original(request, invoice: Invoice) -> bool:
    """
    Claim the ORIGINAL for a browser print. Returns ``True`` when this call claimed it,
    ``False`` when it was already issued (caller must treat the copy as DUPLICATE).
    Serialised by a row lock on the invoice (two devices cannot both claim) and by row
    locks on its BILL print jobs (an agent poll cannot take the original at the same
    time). A pending / unclaimed failed agent job does not block; it is rewritten to
    DUPLICATE so exactly one original is issued. Open bills are never claimed (returns
    ``False``; they print as pre-bills).
    """
    if invoice.status != Invoice.Status.CLOSED:
        return False
    from django.db import transaction

    from apps.printjobs.services import claim_bill_original_from_agents

    with transaction.atomic():
        locked = Invoice.objects.select_for_update().get(pk=invoice.pk)
        if receipt_original_issued(locked):
            return False
        if not claim_bill_original_from_agents(
            tenant_id=locked.tenant_id, invoice_id=locked.id
        ):
            return False
        record_audit(
            action=RECEIPT_ORIGINAL_ACTION,
            tenant=invoice.tenant,
            actor=_actor(request),
            object_type="Invoice",
            object_id=str(invoice.id),
            request_id=getattr(request, "request_id", "") or "",
            payload={"number": invoice.number},
        )
    return True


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


# --- print on request (quick-bill.md § Print on request) --------------------------------

PRINT_KIND_PRE_BILL = "pre_bill"
PRINT_KIND_ORIGINAL = "original"


class NoBillPrinter(Exception):
    """No print app would print this bill → 409 ``no_bill_printer``."""

    code = "no_bill_printer"

    def __init__(self):
        super().__init__("No printer prints bills here — use Print / Save PDF on the bill page.")


class AlreadyPrinted(Exception):
    """The closed bill's ORIGINAL was already issued (or is queued) → 409 ``already_printed``."""

    code = "already_printed"

    def __init__(self):
        super().__init__("This bill was already printed — use Reprint (prints DUPLICATE).")


def print_bill_on_request(*, tenant, invoice: Invoice):
    """``POST …/print/``: send the bill to the shop's bill printer. Returns ``(kind, job)``.

    Under the invoice row lock (serialised with close, the browser original claim and other
    taps): a VOID bill raises ``InvoiceNotOpen``; no print app for it → ``NoBillPrinter``;
    an OPEN bill → pre-bill job + the pre-bill marker; a CLOSED bill → its ORIGINAL BILL job
    unless the original was issued (``receipt_original_issued``) or an original job is still
    queued (``bill_original_queued``) → ``AlreadyPrinted``. Two taps never queue two
    originals. Stale pending jobs are expired first, so a slip no app took never blocks."""
    from django.db import transaction

    from apps.billing.locking import InvoiceNotOpen, lock_invoice
    from apps.billing.services import mark_pre_bill_printed
    from apps.printjobs.services import (
        bill_original_queued,
        bill_printer_available,
        enqueue_bill_if_enabled,
        enqueue_pre_bill_if_enabled,
        expire_stale_print_jobs,
    )

    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    expire_stale_print_jobs(tenant=tenant)
    with transaction.atomic():
        locked = lock_invoice(tenant, invoice.pk)
        if locked.status == Invoice.Status.VOID:
            raise InvoiceNotOpen(locked.status)
        if not bill_printer_available(tenant, invoice=locked):
            raise NoBillPrinter()
        if locked.status == Invoice.Status.OPEN:
            job = enqueue_pre_bill_if_enabled(tenant=tenant, invoice=locked)
            if job is None:
                raise NoBillPrinter()
            mark_pre_bill_printed(tenant=tenant, invoice=locked)
            return PRINT_KIND_PRE_BILL, job
        if receipt_original_issued(locked) or bill_original_queued(
            tenant_id=locked.tenant_id, invoice_id=locked.id
        ):
            raise AlreadyPrinted()
        job = enqueue_bill_if_enabled(tenant=tenant, invoice=locked)
        if job is None:
            raise NoBillPrinter()
        return PRINT_KIND_ORIGINAL, job
