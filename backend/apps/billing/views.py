from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from django.db import transaction

from apps.billing import selectors
from apps.billing.controls import (
    audit_close,
    audit_payment,
    guard_and_audit_pricing,
    pricing_snapshot,
)
from apps.billing.serializers import (
    InvoiceCreateSerializer,
    InvoiceLineCreateSerializer,
    InvoicePricingSerializer,
    InvoiceSerializer,
    InvoiceSettleSerializer,
    PaymentCreateSerializer,
    UnpaidBillSerializer,
)
from apps.billing.services import (
    add_invoice_line,
    close_invoice,
    create_invoice,
    discard_open_invoice,
    invoice_amount_due,
    mark_pre_bill_printed,
    record_payment,
    recalculate_invoice,
    set_invoice_pricing,
    split_payment_amounts,
)
from apps.billing.receipt import build_receipt
from apps.billing.locking import IdempotencyConflict, InvoiceNotOpen, conflict_response
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.billing_permissions import bill_permission_denied_response
from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap
from apps.core.staff_attribution import acting_staff
from apps.sync.idempotency import idempotent


def _require_tenant(request):
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        return None, Response(
            error_envelope(
                code="tenant_required",
                message="X-Tenant-Slug header required",
                request_id=getattr(request, "request_id", None),
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return tenant, None


def _require_auth(request, rid):
    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )
    return None


def _locked_response(inv, rid):
    """409 when the bill is CLOSED / VOID — closed invoices are immutable (billing.md)."""
    from apps.billing.models import Invoice

    if inv.status != Invoice.Status.OPEN:
        return conflict_response(InvoiceNotOpen(inv.status), rid)
    return None


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.BILL_HISTORY, write=Cap.BILLING_WRITE)])
@idempotent
def invoices(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        # Bill history: ?status=&from=&to=&q=&branch=&taken_by=&method=&totals=&limit=&offset=
        # (billing.md § Bill history, staff-sales.md)
        try:
            qs, page = selectors.search_invoices(tenant, request.query_params, request=request)
        except ValueError as exc:
            field = getattr(exc, "field", None)  # selectors.HistoryFilterError
            return Response(
                error_envelope(
                    code="validation_error",
                    message=str(exc),
                    details={field: str(exc)} if field else None,
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            envelope(
                data=InvoiceSerializer(qs, many=True).data, request_id=rid, meta=page
            )
        )

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    ser = InvoiceCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    inv = create_invoice(
        tenant=tenant, taken_by=acting_staff(request), **ser.validated_data  # staff-sales.md
    )
    inv = selectors.get_invoice(tenant, inv.id)
    return Response(
        envelope(data=InvoiceSerializer(inv).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.BILLING_READ)])
def invoice_detail(request, invoice_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(
                code="not_found",
                message="Invoice not found",
                request_id=getattr(request, "request_id", None),
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    return Response(
        envelope(
            data=InvoiceSerializer(inv).data,
            request_id=getattr(request, "request_id", None),
        )
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
@idempotent
def add_line(request, invoice_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(code="not_found", message="Invoice not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    locked = _locked_response(inv, rid)
    if locked:
        return locked

    ser = InvoiceLineCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        menu_item = MenuItem.objects.for_tenant(tenant).get(pk=data["menu_item_id"])
        variant = None
        if data.get("variant_id"):
            variant = MenuItemVariant.objects.for_tenant(tenant).get(pk=data["variant_id"])
        add_invoice_line(
            tenant=tenant,
            invoice=inv,
            menu_item=menu_item,
            quantity=data["quantity"],
            tax_rate=data.get("tax_rate"),
            variant=variant,
        )
    except (MenuItem.DoesNotExist, MenuItemVariant.DoesNotExist):
        return Response(
            error_envelope(code="not_found", message="Menu item/variant not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    except InvoiceNotOpen as exc:
        return conflict_response(exc, rid)
    except ValueError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    inv = selectors.get_invoice(tenant, invoice_id)
    return Response(envelope(data=InvoiceSerializer(inv).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
def add_payment(request, invoice_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(code="not_found", message="Invoice not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    ser = PaymentCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = dict(ser.validated_data)
    if not data.get("idempotency_key"):
        data["idempotency_key"] = (request.headers.get("Idempotency-Key") or "").strip()[:64]
    try:
        payment = record_payment(
            tenant=tenant, invoice=inv, received_by=acting_staff(request), **data  # staff-sales.md
        )
    except (InvoiceNotOpen, IdempotencyConflict) as exc:
        return conflict_response(exc, rid)
    except ValueError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    replayed = bool(getattr(payment, "replayed", False))
    if not replayed:
        audit_payment(request, inv, payment)
        from apps.printjobs.services import enqueue_drawer_kick_for_payment

        enqueue_drawer_kick_for_payment(request=request, invoice=inv, payment=payment)  # cash only

    inv = selectors.get_invoice(tenant, invoice_id)
    return Response(
        envelope(
            data=InvoiceSerializer(inv).data,
            request_id=rid,
            meta={"payment_id": str(payment.id), "replayed": replayed},
        )
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
@idempotent
def set_pricing(request, invoice_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(code="not_found", message="Invoice not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    locked = _locked_response(inv, rid)
    if locked:
        return locked

    ser = InvoicePricingSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    before = pricing_snapshot(inv)
    # Adding/increasing a discount needs a reason + manager approval; the whole change
    # rolls back if approval is missing (billing/controls.py).
    with transaction.atomic():
        try:
            inv = set_invoice_pricing(tenant=tenant, invoice=inv, **ser.validated_data)
        except InvoiceNotOpen as exc:
            return conflict_response(exc, rid)
        except ValueError as exc:
            return Response(
                error_envelope(code="billing_error", message=str(exc), request_id=rid),
                status=status.HTTP_400_BAD_REQUEST,
            )
        guard_and_audit_pricing(request, inv, before)

    inv = selectors.get_invoice(tenant, invoice_id)
    return Response(envelope(data=InvoiceSerializer(inv).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
@idempotent
def close(request, invoice_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(code="not_found", message="Invoice not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    try:
        closed = close_invoice(tenant=tenant, invoice=inv, request_id=rid or "")
    except InvoiceNotOpen as exc:
        return conflict_response(exc, rid)
    except ValueError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    if not getattr(closed, "already_closed", False):
        audit_close(request, closed)

    inv = selectors.get_invoice(tenant, invoice_id)
    return Response(
        envelope(
            data=InvoiceSerializer(inv).data,
            request_id=rid,
            # quick-bill.md § Printing when a bill is paid: true when this close did not
            # print the tax invoice because the guest holds a same-total pre-bill.
            meta={"bill_print_skipped": bool(getattr(closed, "bill_print_skipped", False))},
        )
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
@idempotent
def discard(request, invoice_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(code="not_found", message="Invoice not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    locked = _locked_response(inv, rid)
    if locked:
        return locked
    from apps.audit.services import audit_request

    reason = str(request.data.get("reason") or "").strip()[:255]
    # The fiscal number is assigned at close, so voiding an OPEN unpaid bill never leaves a
    # gap in the series (invoice-numbering.md). A bill the guest already has (pre-bill
    # printed, its print-app slip still on the way, or a counter pay-later bill, printed or
    # not — quick-bill.md § Leaving an open bill) needs ``Approval.DISCARD_INVOICE`` unless
    # the shop skips it (manager-approval.md § Shop setting); checked after the discard so a
    # 403 rolls it back. Always audited.
    from apps.printjobs.services import pre_bill_on_its_way

    slip_on_its_way = inv.status == inv.Status.OPEN and pre_bill_on_its_way(tenant=tenant, invoice=inv)
    with transaction.atomic():
        try:
            discarded = discard_open_invoice(tenant=tenant, invoice=inv)
        except InvoiceNotOpen as exc:
            return conflict_response(exc, rid)
        except ValueError as exc:
            return Response(
                error_envelope(code="billing_error", message=str(exc), request_id=rid),
                status=status.HTTP_400_BAD_REQUEST,
            )
        approver = None
        if discarded.pre_bill_printed_at or slip_on_its_way or discarded.pay_later:
            from apps.core.approvals import Approval, consume_manager_approval

            approver = consume_manager_approval(
                request, Approval.DISCARD_INVOICE, object_id=discarded.id
            )
        audit_request(
            request,
            action="invoice.discard",
            object_type="Invoice",
            object_id=str(discarded.id),
            before={"status": "open"},
            after={"status": discarded.status},
            payload={
                "number": discarded.number,
                "total": str(discarded.total),
                "reason": reason,
                "printed": bool(discarded.pre_bill_printed_at),
            },
            approver=approver,
        )
    inv = selectors.get_invoice(tenant, invoice_id)
    return Response(envelope(data=InvoiceSerializer(inv).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
@idempotent
def no_charge(request, invoice_id):
    """Whole bill on the house (line-discounts.md): every line complimentary, total 0.
    Open bill, no payments, reason ≥ 3; ``Approval.NO_CHARGE`` bound to the invoice."""
    from apps.audit.services import record_audit
    from apps.billing.line_discounts import LineDiscountError
    from apps.billing.serializers import InvoiceNoChargeSerializer
    from apps.billing.services import set_invoice_no_charge
    from apps.core.approvals import Approval, consume_manager_approval

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err
    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(code="not_found", message="Invoice not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    locked = _locked_response(inv, rid)
    if locked:
        return locked
    ser = InvoiceNoChargeSerializer(data=request.data or {})
    if not ser.is_valid():
        return Response(
            error_envelope(
                code="validation_error",
                message="Give a reason (at least 3 characters).",
                details=ser.errors,
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    def _bad(message, details=None):
        return Response(
            error_envelope(code="validation_error", message=message, details=details, request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        # A missing approval (403) raises out of this block and rolls everything back.
        with transaction.atomic():
            inv, summary = set_invoice_no_charge(
                tenant=tenant, invoice=inv, reason=ser.validated_data.get("reason") or ""
            )
            approver = consume_manager_approval(request, Approval.NO_CHARGE, object_id=inv.id)
            record_audit(
                action="invoice.no_charge",
                tenant=tenant,
                actor=request.user,
                object_type="Invoice",
                object_id=str(inv.id),
                request_id=rid or "",
                payload={
                    "number": inv.number,
                    "lines": summary["lines"],
                    "gross": summary["gross"],
                    "reason": summary["reason"],
                    "approved_by": str(approver.id),
                },
            )
    except LineDiscountError as exc:
        return _bad(str(exc), {exc.field: [str(exc)]})
    except InvoiceNotOpen as exc:
        return conflict_response(exc, rid)
    except ValueError as exc:
        return _bad(str(exc))
    inv = selectors.get_invoice(tenant, invoice_id)
    return Response(envelope(data=InvoiceSerializer(inv).data, request_id=rid))


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.BILLING_READ)])
def receipt(request, invoice_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(code="not_found", message="Invoice not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        data = build_receipt(tenant=tenant, invoice=inv)
    except ValueError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    # Read-only: says DUPLICATE once the original was issued (printed by the agent,
    # claimed via POST …/receipt/print/, or reprinted). Viewing never claims it.
    from apps.billing.controls import receipt_original_issued

    if receipt_original_issued(inv):
        data["is_duplicate"] = True

    payload = data  # build_receipt already returns JSON-safe strings
    return Response(envelope(data=payload, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.BILLING_READ, write=Cap.BILLING_READ)])
def receipt_print(request, invoice_id):
    """
    Browser print of a bill (receipt.md). Closed bill: atomically claims the ORIGINAL
    (``meta.claimed = true``); if it was already issued the payload says DUPLICATE and
    ``meta.claimed = false`` — the client must then use ``POST …/reprint/``. Open bill:
    pre-bill payload, nothing claimed.
    """
    from apps.billing.controls import claim_receipt_original

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(code="not_found", message="Invoice not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        data = build_receipt(tenant=tenant, invoice=inv)
    except ValueError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    claimed = claim_receipt_original(request, inv)
    if inv.status == inv.Status.CLOSED and not claimed:
        data["is_duplicate"] = True
    if inv.status == inv.Status.OPEN:
        # Browser pre-bill (quick-bill.md § Printing when a bill is paid). Targeted UPDATE
        # on status=open: a bill closed meanwhile is left untouched.
        mark_pre_bill_printed(tenant=tenant, invoice=inv)
    return Response(envelope(data=data, request_id=rid, meta={"claimed": claimed}))


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.BILLING_READ, write=Cap.BILLING_READ)])
@idempotent
def print_bill(request, invoice_id):
    """Send the bill to the shop's bill printer (quick-bill.md § Print on request). Open bill
    → pre-bill job (+ marker); closed bill → its ORIGINAL job, once. Same rights as
    ``…/receipt/print/``. 409 ``no_bill_printer`` / ``already_printed`` / ``invoice_void``."""
    from apps.billing.controls import AlreadyPrinted, NoBillPrinter, print_bill_on_request

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(code="not_found", message="Invoice not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        kind, job = print_bill_on_request(tenant=tenant, invoice=inv)
    except (NoBillPrinter, AlreadyPrinted) as exc:
        return Response(
            error_envelope(code=exc.code, message=str(exc), request_id=rid),
            status=status.HTTP_409_CONFLICT,
        )
    except InvoiceNotOpen as exc:
        return conflict_response(exc, rid)
    except ValueError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(data={"kind": kind, "print_job_id": str(job.id)}, request_id=rid)
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
@idempotent
def set_buyer(request, invoice_id):
    """B2B buyer name/GSTIN/address/phone + place of supply on an open bill (billing.md)."""
    from apps.billing.legal import BuyerValidationError, set_buyer_details
    from apps.billing.serializers import InvoiceBuyerSerializer

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(code="not_found", message="Invoice not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    locked = _locked_response(inv, rid)
    if locked:
        return locked
    ser = InvoiceBuyerSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        set_buyer_details(tenant=tenant, invoice=inv, data=ser.validated_data)
    except BuyerValidationError as exc:
        return Response(
            error_envelope(
                code="validation_error",
                message=str(exc),
                request_id=rid,
                details=exc.errors,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    inv = selectors.get_invoice(tenant, invoice_id)
    return Response(envelope(data=InvoiceSerializer(inv).data, request_id=rid))


# --- quick bill: unpaid bills + settle (quick-bill.md) --------------------------------


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.BILLING_READ)])
def unpaid_invoices(request):
    """Open bills of the request branch (X-Branch-Id), oldest first, max 100 — the counter's
    Unpaid bills strip. Billing rights only (403 ``bill_forbidden``)."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err
    rows = selectors.list_unpaid_invoices(tenant, branch=getattr(request, "branch", None))
    return Response(
        envelope(
            data=UnpaidBillSerializer(rows, many=True).data,
            request_id=rid,
            meta={"count": len(rows), "limit": selectors.UNPAID_BILLS_CAP},
        )
    )


class _SettleAbort(Exception):
    """Carry an error response out of the settle transaction (rolls it back)."""

    def __init__(self, response: Response):
        super().__init__("settle aborted")
        self.response = response


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
@idempotent
def settle(request, invoice_id):
    """Pay whatever is still due and close, in one transaction (quick-bill.md): the ticket's
    "Pay due · close" made atomic. Payment key ``settle:<invoice id>`` (a repeat never pays
    twice); split ``payments`` use ``settle:<invoice id>:<method>``, the last part takes the
    rest. An already-closed bill comes back unchanged; a void bill → 409. Same audits,
    drawer kick, stock, fiscal number and bill print as ``…/payments/`` + ``…/close/``."""
    from apps.billing.locking import assert_open, lock_invoice

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    inv = selectors.get_invoice(tenant, invoice_id)
    if inv is None:
        return Response(
            error_envelope(code="not_found", message="Invoice not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    ser = InvoiceSettleSerializer(data=request.data or {})
    ser.is_valid(raise_exception=True)
    data = ser.validated_data

    def _billing_error(exc):
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    already_closed = False
    bill_print_skipped = False
    try:
        with transaction.atomic():
            locked = lock_invoice(tenant, inv.pk)
            if locked.status == locked.Status.CLOSED:
                already_closed = True
            else:
                assert_open(locked)  # VOID → InvoiceNotOpen → 409
                locked = recalculate_invoice(locked)
                due = invoice_amount_due(locked)
                expected = data.get("expected_due")
                if expected is not None and expected != due:
                    raise _SettleAbort(
                        Response(
                            error_envelope(
                                code="total_changed",
                                message=f"Amount due is now {due} (the screen showed {expected}).",
                                details={"amount_due": str(due), "expected_due": str(expected)},
                                request_id=rid,
                            ),
                            status=status.HTTP_409_CONFLICT,
                        )
                    )
                if due > 0:
                    from apps.printjobs.services import enqueue_drawer_kick_for_payment

                    if data.get("payments"):
                        # Split pay: typed parts, the last takes the rest (quick-bill.md).
                        parts = [
                            (method, amount, reference, f"settle:{locked.id}:{method}")
                            for method, amount, reference in split_payment_amounts(
                                due, data["payments"]
                            )
                        ]
                    else:
                        parts = [
                            (data["method"], due, data.get("reference") or "", f"settle:{locked.id}")
                        ]
                    for method, amount, reference, key in parts:
                        payment = record_payment(
                            tenant=tenant,
                            invoice=locked,
                            method=method,
                            amount=amount,
                            reference=reference,
                            idempotency_key=key,
                            received_by=acting_staff(request),  # staff-sales.md
                        )
                        if not getattr(payment, "replayed", False):
                            audit_payment(request, locked, payment)
                            enqueue_drawer_kick_for_payment(
                                request=request, invoice=locked, payment=payment
                            )
                closed = close_invoice(tenant=tenant, invoice=locked, request_id=rid or "")
                if not getattr(closed, "already_closed", False):
                    audit_close(request, closed)
                bill_print_skipped = bool(getattr(closed, "bill_print_skipped", False))
    except _SettleAbort as exc:
        return exc.response
    except (InvoiceNotOpen, IdempotencyConflict) as exc:
        return conflict_response(exc, rid)
    except ValueError as exc:
        return _billing_error(exc)

    inv = selectors.get_invoice(tenant, invoice_id)
    return Response(
        envelope(
            data=InvoiceSerializer(inv).data,
            request_id=rid,
            meta={"already_closed": already_closed, "bill_print_skipped": bill_print_skipped},
        )
    )
