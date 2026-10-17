from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.catalog.modifier_services import ModifierSelectionError
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.billing_permissions import bill_permission_denied_response
from apps.core.exceptions import envelope, error_envelope
from apps.orders import selectors
from apps.orders.serializers import (
    BillOrderSerializer,
    KdsOrderSerializer,
    LineQuantitySerializer,
    LineSeatSerializer,
    LineStatusSerializer,
    LineVoidSerializer,
    OrderCancelSerializer,
    OrderCreateSerializer,
    OrderLineCreateSerializer,
    OrderSerializer,
)
from apps.orders.services import (
    add_order_line,
    cancel_order,
    create_invoice_from_order,
    line_needs_void_approval,
    order_needs_cancel_approval,
    create_order,
    send_to_kitchen,
    set_line_quantity,
    line_qty_change_needs_approval,
    set_line_seat,
    set_line_status,
    void_order_line,
)
from apps.tables.models import Table
from apps.core.approvals import Approval, consume_manager_approval
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap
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


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.ORDERS_READ, write=Cap.ORDERS_WRITE)])
@idempotent
def orders(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        no_table_raw = (request.query_params.get("no_table") or "").lower()
        active_raw = (request.query_params.get("active") or "").lower()
        no_table = None
        if no_table_raw in ("1", "true", "yes"):
            no_table = True
        elif no_table_raw in ("0", "false", "no"):
            no_table = False
        active = active_raw in ("1", "true", "yes")
        qs = selectors.list_orders(
            tenant,
            status=request.query_params.get("status"),
            no_table=no_table,
            active=active,
            branch=getattr(request, "branch", None),
        )
        # Opt-in ?limit=&offset=; history (not active=1) is capped (api-envelope.md).
        from apps.core.pagination import PaginationError, paginate

        try:
            rows, page = paginate(qs, request.query_params, cap=None if active else selectors.ORDERS_HISTORY_CAP)
        except PaginationError as exc:
            return Response(
                error_envelope(code="validation_error", message=str(exc), request_id=rid),
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            envelope(data=OrderSerializer(rows, many=True).data, request_id=rid, meta=page)
        )

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    ser = OrderCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    table = None
    table_id = data.pop("table_id", None)
    if table_id:
        try:
            table = Table.objects.for_tenant(tenant).get(pk=table_id)
        except Table.DoesNotExist:
            return Response(
                error_envelope(code="not_found", message="Table not found", request_id=rid),
                status=status.HTTP_404_NOT_FOUND,
            )
    try:
        order = create_order(
            tenant=tenant,
            table=table,
            branch=getattr(request, "branch", None),
            **data,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, order.id)
    return Response(
        envelope(data=OrderSerializer(order).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.ORDERS_READ)])
def order_detail(request, order_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    order = selectors.get_order(tenant, order_id)
    if order is None:
        return Response(
            error_envelope(
                code="not_found",
                message="Order not found",
                request_id=getattr(request, "request_id", None),
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    return Response(
        envelope(
            data=OrderSerializer(order).data,
            request_id=getattr(request, "request_id", None),
        )
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.KDS_READ)])
def kds(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    qs = selectors.kds_queue(tenant, branch=getattr(request, "branch", None))
    return Response(
        envelope(
            data=KdsOrderSerializer(qs, many=True).data,
            request_id=getattr(request, "request_id", None),
        )
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def add_line(request, order_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    order = selectors.get_order(tenant, order_id)
    if order is None:
        return Response(
            error_envelope(code="not_found", message="Order not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    ser = OrderLineCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        menu_item = MenuItem.objects.for_tenant(tenant).get(pk=data["menu_item_id"])
        variant = None
        if data.get("variant_id"):
            variant = MenuItemVariant.objects.for_tenant(tenant).get(pk=data["variant_id"])
        add_order_line(
            tenant=tenant,
            order=order,
            menu_item=menu_item,
            quantity=data["quantity"],
            variant=variant,
            kitchen_note=data.get("kitchen_note", ""),
            seat=data.get("seat", ""),
            modifier_option_ids=data.get("modifier_option_ids") or [],
        )
    except (MenuItem.DoesNotExist, MenuItemVariant.DoesNotExist):
        return Response(
            error_envelope(code="not_found", message="Menu item/variant not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    except ModifierSelectionError as exc:
        # modifiers.md: 400 validation_error, message names the group.
        return Response(
            error_envelope(
                code="validation_error",
                message=str(exc),
                details={"modifier_option_ids": [str(exc)]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    order = selectors.get_order(tenant, order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def send_kitchen(request, order_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    order = selectors.get_order(tenant, order_id)
    if order is None:
        return Response(
            error_envelope(code="not_found", message="Order not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        send_to_kitchen(tenant=tenant, order=order)
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def cancel(request, order_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    order = selectors.get_order(tenant, order_id)
    if order is None:
        return Response(
            error_envelope(code="not_found", message="Order not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    ser = OrderCancelSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    approver = None
    if order_needs_cancel_approval(order):
        approver = consume_manager_approval(request, Approval.CANCEL_ORDER, object_id=order.id)
    try:
        cancel_order(
            tenant=tenant,
            order=order,
            reason=ser.validated_data["reason"],
            actor=request.user,
            approved_by=approver,
            request_id=rid or "",
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.KDS_BUMP)])
@idempotent
def line_status(request, line_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    line = selectors.get_line(tenant, line_id)
    if line is None:
        return Response(
            error_envelope(code="not_found", message="Order line not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    ser = LineStatusSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        set_line_status(
            tenant=tenant,
            line=line,
            status=ser.validated_data["status"],
            actor=request.user,
            request_id=rid or "",
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, line.order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def line_void(request, line_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    line = selectors.get_line(tenant, line_id)
    if line is None:
        return Response(
            error_envelope(code="not_found", message="Order line not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    ser = LineVoidSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    # Manager PIN once the line has been fired to the kitchen (manager-approval.md).
    approver = None
    if line_needs_void_approval(line):
        approver = consume_manager_approval(request, Approval.VOID_LINE, object_id=line.id)
    try:
        void_order_line(
            tenant=tenant,
            line=line,
            reason=ser.validated_data["reason"],
            actor=request.user if request.user.is_authenticated else None,
            request_id=rid or "",
            approved_by=approver,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, line.order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def line_seat(request, line_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    line = selectors.get_line(tenant, line_id)
    if line is None:
        return Response(
            error_envelope(code="not_found", message="Line not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    ser = LineSeatSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        set_line_seat(
            tenant=tenant, line=line, seat=ser.validated_data.get("seat", "")
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, line.order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def line_quantity(request, line_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    line = selectors.get_line(tenant, line_id)
    if line is None:
        return Response(
            error_envelope(code="not_found", message="Line not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    ser = LineQuantitySerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    quantity = ser.validated_data["quantity"]
    reason = (ser.validated_data.get("reason") or "").strip()
    # Lowering a fired line = partial void → reason + manager PIN (manager-approval.md).
    approver = None
    if line_qty_change_needs_approval(line, quantity):
        if len(reason) < 3:
            return Response(
                error_envelope(
                    code="validation_error",
                    message="A reason is required to reduce an item already sent to the kitchen.",
                    request_id=rid,
                    details={"reason": ["min 3 characters"]},
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        approver = consume_manager_approval(request, Approval.VOID_LINE, object_id=line.id)
    try:
        set_line_quantity(
            tenant=tenant,
            line=line,
            quantity=quantity,
            reason=reason,
            actor=request.user,
            approved_by=approver,
            request_id=rid or "",
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, line.order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def bill_order(request, order_id):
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

    order = selectors.get_order(tenant, order_id)
    if order is None:
        return Response(
            error_envelope(code="not_found", message="Order not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    ser = BillOrderSerializer(data=request.data or {})
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    filter_by_seat = "seat" in (request.data or {})
    try:
        create_invoice_from_order(
            tenant=tenant,
            order=order,
            line_ids=data.get("line_ids"),
            seat=data.get("seat") if filter_by_seat else None,
            filter_by_seat=filter_by_seat,
            client_uuid=data.get("client_uuid"),
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))
