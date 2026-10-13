from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.billing import selectors
from apps.billing.serializers import (
    InvoiceCreateSerializer,
    InvoiceLineCreateSerializer,
    InvoicePricingSerializer,
    InvoiceSerializer,
    PaymentCreateSerializer,
)
from apps.billing.services import (
    add_invoice_line,
    close_invoice,
    create_invoice,
    discard_open_invoice,
    record_payment,
    set_invoice_pricing,
)
from apps.billing.receipt import build_receipt
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.billing_permissions import bill_permission_denied_response
from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap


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


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.BILLING_READ, write=Cap.BILLING_WRITE)])
def invoices(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        status_q = request.query_params.get("status")
        qs = selectors.list_invoices(tenant, status=status_q or None)
        return Response(
            envelope(data=InvoiceSerializer(qs, many=True).data, request_id=rid)
        )

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    ser = InvoiceCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    inv = create_invoice(tenant=tenant, **ser.validated_data)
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
    try:
        record_payment(tenant=tenant, invoice=inv, **ser.validated_data)
    except ValueError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    inv = selectors.get_invoice(tenant, invoice_id)
    return Response(envelope(data=InvoiceSerializer(inv).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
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

    ser = InvoicePricingSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        set_invoice_pricing(tenant=tenant, invoice=inv, **ser.validated_data)
    except ValueError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    inv = selectors.get_invoice(tenant, invoice_id)
    return Response(envelope(data=InvoiceSerializer(inv).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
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
        close_invoice(tenant=tenant, invoice=inv, request_id=rid or "")
    except ValueError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    inv = selectors.get_invoice(tenant, invoice_id)
    return Response(envelope(data=InvoiceSerializer(inv).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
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
    try:
        discard_open_invoice(tenant=tenant, invoice=inv)
    except ValueError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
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

    payload = {
        **data,
        "subtotal": str(data["subtotal"]),
        "discount_amount": str(data["discount_amount"]),
        "service_charge_amount": str(data["service_charge_amount"]),
        "taxable_value": str(data["taxable_value"]),
        "tax_amount": str(data["tax_amount"]),
        "gst_total": str(data["gst_total"]),
        "gst_rate_percent": str(data["gst_rate_percent"]),
        "cgst_rate_percent": (
            str(data["cgst_rate_percent"])
            if data.get("cgst_rate_percent") is not None
            else None
        ),
        "sgst_rate_percent": (
            str(data["sgst_rate_percent"])
            if data.get("sgst_rate_percent") is not None
            else None
        ),
        "cgst_amount": str(data["cgst_amount"]) if data.get("cgst_amount") is not None else None,
        "sgst_amount": str(data["sgst_amount"]) if data.get("sgst_amount") is not None else None,
        "total": str(data["total"]),
        "lines": [
            {
                **ln,
                "quantity": str(ln["quantity"]),
                "unit_price": str(ln["unit_price"]),
                "line_total": str(ln["line_total"]),
            }
            for ln in data["lines"]
        ],
        "payments": [{**p, "amount": str(p["amount"])} for p in data["payments"]],
    }
    return Response(envelope(data=payload, request_id=rid))
