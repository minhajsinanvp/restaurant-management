"""Credit notes + reprint endpoints (mounted under /api/v1/billing/).

Contracts: docs/v2/types/credit-notes.md, docs/v2/types/billing.md (Reprint).
"""
from __future__ import annotations

from django.db import transaction
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.services import audit_request
from apps.billing import selectors as billing_selectors
from apps.billing.locking import IdempotencyConflict, InvoiceNotClosed, conflict_response
from apps.billing.receipt import build_receipt
from apps.core.approvals import Approval, consume_manager_approval
from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap
from apps.fiscal import selectors
from apps.fiscal.receipt import build_credit_note_receipt
from apps.fiscal.serializers import CreditNoteCreateSerializer, CreditNoteSerializer
from apps.fiscal.services import (
    CreditNoteError,
    create_credit_note,
    mark_credit_note_reprinted,
    mark_invoice_reprinted,
    remaining_for_invoice,
)


def _rid(request):
    return getattr(request, "request_id", None)


def _not_found(rid, what: str = "Invoice"):
    return Response(
        error_envelope(code="not_found", message=f"{what} not found", request_id=rid),
        status=status.HTTP_404_NOT_FOUND,
    )


def _bad_request(rid, exc, code="validation_error"):
    return Response(
        error_envelope(code=getattr(exc, "code", code), message=str(exc), request_id=rid),
        status=status.HTTP_400_BAD_REQUEST,
    )


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.BILL_HISTORY, write=Cap.REFUND)])
def invoice_credit_notes(request, invoice_id):
    """GET: notes + what is left to credit. POST: issue a credit note (Approval.REFUND)."""
    tenant = request.tenant
    rid = _rid(request)
    inv = billing_selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return _not_found(rid)

    if request.method == "GET":
        notes, _ = selectors.search_credit_notes(tenant, {"invoice": str(inv.id), "limit": "200"})
        return Response(
            envelope(
                data={
                    "credit_notes": CreditNoteSerializer(notes, many=True).data,
                    **remaining_for_invoice(inv),
                },
                request_id=rid,
            )
        )

    if inv.status != inv.Status.CLOSED:
        return conflict_response(
            InvoiceNotClosed("Credit notes can only be issued against a closed bill."), rid
        )
    ser = CreditNoteCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = dict(ser.validated_data)
    key = data.pop("idempotency_key", "") or (request.headers.get("Idempotency-Key") or "")
    key = key.strip()[:64]

    # A retried request with a known key returns the original note without a new PIN.
    if key:
        from apps.fiscal.models import CreditNote

        prior = CreditNote.objects.for_tenant(tenant).filter(idempotency_key=key).first()
        if prior is not None:
            if prior.invoice_id != inv.id:
                return conflict_response(
                    IdempotencyConflict("This refund key was already used for another bill."), rid
                )
            prior = selectors.get_credit_note(tenant, prior.id)
            return Response(
                envelope(
                    data=CreditNoteSerializer(prior).data,
                    request_id=rid,
                    meta={"replayed": True},
                )
            )

    with transaction.atomic():
        # Approval is checked after the note is computed so the token's approved amount
        # can be compared to the real total; a 403 here rolls the note back.
        try:
            note = create_credit_note(
                tenant=tenant,
                invoice=inv,
                mode=data["mode"],
                reason_code=data["reason_code"],
                reason_note=data.get("reason_note", ""),
                refund_method=data["refund_method"],
                lines=data.get("lines"),
                amount=data.get("amount"),
                restock=data.get("restock", False),
                created_by=request.user,
                approved_by=None,
                idempotency_key=key,
                request_id=rid or "",
            )
        except (InvoiceNotClosed, IdempotencyConflict) as exc:
            return conflict_response(exc, rid)
        except CreditNoteError as exc:
            return _bad_request(rid, exc)
        except ValueError as exc:
            return _bad_request(rid, exc, code="billing_error")
        replayed = bool(getattr(note, "replayed", False))
        if not replayed:
            approver = consume_manager_approval(
                request, Approval.REFUND, object_id=inv.id, amount=note.total
            )
            type(note).objects.filter(pk=note.pk).update(approved_by=approver)
            note.approved_by = approver
            audit_request(
                request,
                action="invoice.refund",
                object_type="CreditNote",
                object_id=str(note.id),
                approver=approver,
                payload={
                    "credit_note": note.number,
                    "invoice_id": str(inv.id),
                    "invoice_number": inv.number,
                    "mode": note.mode,
                    "total": str(note.total),
                    "refund_method": note.refund_method,
                    "reason_code": note.reason_code,
                    "reason_note": note.reason_note,
                    "restock": note.restock,
                },
            )
    note = selectors.get_credit_note(tenant, note.id)
    if not replayed:
        from apps.printjobs.services import enqueue_credit_note_if_enabled

        enqueue_credit_note_if_enabled(tenant=tenant, note=note)  # print agent slip
    return Response(
        envelope(data=CreditNoteSerializer(note).data, request_id=rid, meta={"replayed": replayed}),
        status=status.HTTP_200_OK if replayed else status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.BILL_HISTORY)])
def credit_notes(request):
    rid = _rid(request)
    try:
        rows, page = selectors.search_credit_notes(request.tenant, request.query_params)
    except ValueError as exc:
        return _bad_request(rid, exc)
    return Response(
        envelope(data=CreditNoteSerializer(rows, many=True).data, request_id=rid, meta=page)
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.BILL_HISTORY)])
def credit_note_detail(request, note_id):
    rid = _rid(request)
    note = selectors.get_credit_note(request.tenant, note_id)
    if note is None:
        return _not_found(rid, "Credit note")
    return Response(envelope(data=CreditNoteSerializer(note).data, request_id=rid))


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.BILLING_READ)])
def credit_note_receipt(request, note_id):
    """Printable payload. Readable by floor roles so the POS can print right after refund."""
    rid = _rid(request)
    note = selectors.get_credit_note(request.tenant, note_id)
    if note is None:
        return _not_found(rid, "Credit note")
    return Response(envelope(data=build_credit_note_receipt(note), request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
def invoice_reprint(request, invoice_id):
    """
    Reprint a closed bill: ``reprint_count += 1`` (receipt shows DUPLICATE), audited,
    needs Approval.REPRINT for non-managers, enqueues a print job like close does.
    """
    tenant = request.tenant
    rid = _rid(request)
    inv = billing_selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return _not_found(rid)
    if inv.status != inv.Status.CLOSED:
        return conflict_response(InvoiceNotClosed("Only a closed bill can be reprinted."), rid)
    print_job_id = None
    with transaction.atomic():
        approver = consume_manager_approval(request, Approval.REPRINT, object_id=inv.id)
        try:
            inv = mark_invoice_reprinted(tenant=tenant, invoice=inv)
        except InvoiceNotClosed as exc:
            return conflict_response(exc, rid)
        audit_request(
            request,
            action="invoice.reprint",
            object_type="Invoice",
            object_id=str(inv.id),
            approver=approver,
            payload={
                "number": inv.number,
                "reprint_count": inv.reprint_count,
            },
        )
        from apps.printjobs.services import enqueue_bill_if_enabled

        job = enqueue_bill_if_enabled(tenant=tenant, invoice=inv)
        print_job_id = str(job.id) if job is not None else None
    inv = billing_selectors.get_invoice(tenant, invoice_id)
    return Response(
        envelope(
            data=build_receipt(tenant=tenant, invoice=inv),
            request_id=rid,
            meta={"print_job_id": print_job_id, "reprint_count": inv.reprint_count},
        )
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
def credit_note_reprint(request, note_id):
    tenant = request.tenant
    rid = _rid(request)
    note = selectors.get_credit_note(tenant, note_id)
    if note is None:
        return _not_found(rid, "Credit note")
    with transaction.atomic():
        approver = consume_manager_approval(request, Approval.REPRINT, object_id=note.id)
        note = mark_credit_note_reprinted(tenant=tenant, note=note)
        audit_request(
            request,
            action="credit_note.reprint",
            object_type="CreditNote",
            object_id=str(note.id),
            approver=approver,
            payload={
                "number": note.number,
                "reprint_count": note.reprint_count,
            },
        )
    note = selectors.get_credit_note(tenant, note.id)
    from apps.printjobs.services import enqueue_credit_note_if_enabled

    enqueue_credit_note_if_enabled(tenant=tenant, note=note)  # DUPLICATE slip
    return Response(envelope(data=build_credit_note_receipt(note), request_id=rid))
