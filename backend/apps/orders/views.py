from __future__ import annotations

from django.db import transaction
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.services import request_actor
from apps.billing.line_discounts import LineDiscountError
from apps.billing.locking import InvoiceNotOpen, conflict_response
from apps.catalog.modifier_services import ModifierSelectionError
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.billing_permissions import bill_permission_denied_response, user_can_create_bills
from apps.core.exceptions import envelope, error_envelope
from apps.orders import selectors
from apps.orders.serializers import (
    CancelItemsSerializer,
    BillOrderSerializer,
    CheckoutSerializer,
    KdsOrderSerializer,
    LineDiscountSerializer,
    LineNoteSerializer,
    LineQuantitySerializer,
    LineSeatSerializer,
    LineStatusSerializer,
    LineVoidSerializer,
    MergeOrdersSerializer,
    MoveLinesSerializer,
    MoveTableSerializer,
    OrderCancelSerializer,
    OrderCreateSerializer,
    OrderLineCreateSerializer,
    OrderContactSerializer,
    OrderParcelSerializer,
    BillPreviewSerializer,
    OrderSerializer,
    OrderTotalsSerializer,
    OpenOrderSerializer,
    QuickAddSerializer,
    QuickEditSerializer,
    QuickRemoveSerializer,
    QuickSaleSerializer,
)
from apps.orders.services import (
    ParcelBillForbidden,
    ItemUnavailableError,
    add_order_line,
    cancel_order,
    create_invoice_from_order,
    guard_and_audit_line_discount,
    line_needs_void_approval,
    order_needs_cancel_approval,
    create_order,
    send_to_kitchen,
    set_order_parcel,
    set_line_discount,
    set_line_kitchen_note,
    set_line_quantity,
    line_qty_change_needs_approval,
    set_line_seat,
    set_line_status,
    void_order_line,
)
from apps.orders.empty_orders import DropRefused, drop_empty_order
from apps.orders.rings import SNOOZE_MAX, SNOOZE_MIN, mark_served, ring_feed, set_ring
from apps.orders.models import Order
from apps.orders.table_moves import merge_orders, move_order_lines, move_order_table
from apps.tables.models import Table
from apps.core.approvals import Approval, consume_manager_approval
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap
from apps.core.staff_attribution import acting_staff, parse_taken_by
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


def _item_unavailable(exc: ItemUnavailableError, rid):
    """Not available / removed item — item-availability.md § Ordering guard."""
    return Response(
        error_envelope(
            code="item_unavailable",
            message=str(exc),
            details={"menu_item_id": str(exc.menu_item_id)},
            request_id=rid,
        ),
        status=status.HTTP_400_BAD_REQUEST,
    )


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
        # ?token=23 — today's active order with that token, this branch (takeaway-tokens.md).
        token_raw = (request.query_params.get("token") or "").strip()
        token = None
        if token_raw:
            if not token_raw.isdecimal() or len(token_raw) > 9 or int(token_raw) < 1:
                return Response(
                    error_envelope(
                        code="validation_error",
                        message="token must be a whole number from 1",
                        details={"token": "token must be a whole number from 1"},
                        request_id=rid,
                    ),
                    status=status.HTTP_400_BAD_REQUEST,
                )
            token = int(token_raw)
        # ?taken_by=<uuid>|me|none — who took the order (staff-sales.md).
        try:
            taken_by = parse_taken_by(request.query_params.get("taken_by"), request=request)
        except ValueError as exc:
            return Response(
                error_envelope(
                    code="validation_error",
                    message=str(exc),
                    details={"taken_by": str(exc)},
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        qs = selectors.list_orders(
            tenant,
            status=request.query_params.get("status"),
            no_table=no_table,
            active=active,
            branch=getattr(request, "branch", None),
            token=token,
            taken_by=taken_by,
        )
        # Opt-in ?limit=&offset=; history (not active=1) is capped (api-envelope.md).
        from apps.core.pagination import PaginationError, paginate

        uncapped = active or token is not None
        try:
            rows, page = paginate(qs, request.query_params, cap=None if uncapped else selectors.ORDERS_HISTORY_CAP)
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
            taken_by=acting_staff(request),  # staff-sales.md
            audit=True,  # order.create (audit.md § New actions); not on a client_uuid replay
            actor=request_actor(request),
            request_id=rid or "",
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
    from apps.orders.kitchen_times import kds_normal_minutes

    orders = list(selectors.kds_queue(tenant, branch=getattr(request, "branch", None)))
    # Late tickets (service-speed.md § 4): every line's normal minutes in 2 queries.
    context = {"kds_normal_minutes": kds_normal_minutes(tenant, orders)}
    return Response(
        envelope(
            data=KdsOrderSerializer(orders, many=True, context=context).data,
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
    except ItemUnavailableError as exc:
        return _item_unavailable(exc, rid)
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
        send_to_kitchen(
            tenant=tenant, order=order, audit=True, actor=request_actor(request), request_id=rid or ""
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
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def drop_empty(request, order_id):
    """Leaving a ticket with no items (quick-bill.md § Leaving an empty bill): a never-used
    order is removed (token given back when it is still the newest), a used one cancelled."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    try:
        with transaction.atomic():
            result = drop_empty_order(
                tenant=tenant, order_id=order_id, actor=request.user, request_id=rid or ""
            )
    except DropRefused as exc:
        code = status.HTTP_404_NOT_FOUND if exc.code == "not_found" else status.HTTP_409_CONFLICT
        return Response(error_envelope(code=exc.code, message=str(exc), request_id=rid), status=code)
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=result, request_id=rid))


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
        line = set_line_status(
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
        line = void_order_line(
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
def line_note(request, line_id):
    """Edit the kitchen note of a pending line (kitchen-notes.md). Queued offline like the
    other pending-line edits (outbox kind ``order.line_note``); not audited."""
    rid = getattr(request, "request_id", None)
    tenant, err = _require_tenant(request)
    if err:
        return err
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    line = selectors.get_line(tenant, line_id)
    if line is None:
        return Response(
            error_envelope(code="not_found", message="Order line not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    data, err = _move_input(request, LineNoteSerializer, rid)
    if err:
        return err
    try:
        line = set_line_kitchen_note(tenant=tenant, line=line, kitchen_note=data["kitchen_note"])
    except ValueError as exc:
        return _move_error(str(exc), rid)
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
        line = set_line_quantity(
            tenant=tenant,
            line=line,
            quantity=quantity,
            reason=reason,
            actor=request.user,
            approved_by=approver,
            request_id=rid or "",
        )
    except ItemUnavailableError as exc:
        return _item_unavailable(exc, rid)
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, line.order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
@idempotent
def line_discount(request, line_id):
    """Item discount / complimentary (line-discounts.md). Same rights as bill pricing
    (``Cap.BILLING_WRITE`` + ``waiters_can_bill``); approval + audit in one transaction."""
    rid = getattr(request, "request_id", None)
    tenant, err = _require_tenant(request)
    if err:
        return err
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err
    line = selectors.get_line(tenant, line_id)
    if line is None:
        return Response(
            error_envelope(code="not_found", message="Order line not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    data, err = _move_input(request, LineDiscountSerializer, rid)
    if err:
        return err
    try:
        # A missing approval (403) raises out of this block and rolls the change back.
        with transaction.atomic():
            change = set_line_discount(
                tenant=tenant,
                line=line,
                discount_type=data["discount_type"],
                discount_value=data.get("discount_value"),
                reason=data.get("reason") or "",
            )
            guard_and_audit_line_discount(request, change)
    except LineDiscountError as exc:
        return _move_error(str(exc), rid, {exc.field: [str(exc)]})
    except InvoiceNotOpen as exc:
        return conflict_response(exc, rid)
    except ValueError as exc:
        return _move_error(str(exc), rid)
    order = selectors.get_order(tenant, change.line.order_id)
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


# --- table moves (table-moves.md) ---------------------------------------------------
# Cap.ORDERS_WRITE (floor roles), no manager PIN (no money changes), audited in the
# service. Idempotency-Key honoured like the other POS mutations; never queued offline.


def _move_error(message: str, rid, details=None):
    """400 ``validation_error`` with a staff-readable message (table-moves.md § Errors)."""
    return Response(
        error_envelope(code="validation_error", message=message, details=details, request_id=rid),
        status=status.HTTP_400_BAD_REQUEST,
    )


def _first_error(errors) -> str:
    """First message out of DRF ``serializer.errors`` (staff-readable)."""
    if isinstance(errors, dict):
        for value in errors.values():
            msg = _first_error(value)
            if msg:
                return msg
    elif isinstance(errors, (list, tuple)):
        for value in errors:
            msg = _first_error(value)
            if msg:
                return msg
    elif errors:
        return str(errors)
    return ""


def _move_input(request, serializer_class, rid):
    ser = serializer_class(data=request.data or {})
    if not ser.is_valid():
        return None, _move_error(_first_error(ser.errors) or "Validation failed", rid, ser.errors)
    return ser.validated_data, None


def _move_order_or_error(request, order_id, rid):
    """(tenant, ``<id>`` order, None) or (…, error response); 404 when not in this shop."""
    tenant, err = _require_tenant(request)
    if err:
        return None, None, err
    auth_err = _require_auth(request, rid)
    if auth_err:
        return None, None, auth_err
    order = Order.objects.for_tenant(tenant).filter(pk=order_id).first()
    if order is None:
        return tenant, None, Response(
            error_envelope(code="not_found", message="Order not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    return tenant, order, None


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def move_table(request, order_id):
    rid = getattr(request, "request_id", None)
    tenant, order, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    data, err = _move_input(request, MoveTableSerializer, rid)
    if err:
        return err
    table = Table.objects.for_tenant(tenant).filter(pk=data["table_id"]).first()
    if table is None:
        return _move_error("Table not found.", rid, {"table_id": ["not found"]})
    try:
        move_order_table(
            tenant=tenant, order=order, table=table, actor=request.user, request_id=rid or ""
        )
    except ValueError as exc:  # TableMoveError and the table services' refusals
        return _move_error(str(exc), rid)
    order = selectors.get_order(tenant, order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def merge(request, order_id):
    rid = getattr(request, "request_id", None)
    tenant, target, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    data, err = _move_input(request, MergeOrdersSerializer, rid)
    if err:
        return err
    ids = list(data["order_ids"])
    found = set(Order.objects.for_tenant(tenant).filter(pk__in=ids).values_list("id", flat=True))
    if len(found) != len(set(ids)):
        return _move_error("Some tickets were not found.", rid, {"order_ids": ["not found"]})
    try:
        merge_orders(
            tenant=tenant, target=target, source_ids=ids, actor=request.user, request_id=rid or ""
        )
    except ValueError as exc:
        return _move_error(str(exc), rid)
    target = selectors.get_order(tenant, order_id)
    return Response(envelope(data=OrderSerializer(target).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def move_lines(request, order_id):
    rid = getattr(request, "request_id", None)
    tenant, source, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    data, err = _move_input(request, MoveLinesSerializer, rid)
    if err:
        return err
    to_order = to_table = None
    if data.get("to_order_id"):
        to_order = Order.objects.for_tenant(tenant).filter(pk=data["to_order_id"]).first()
        if to_order is None:
            return _move_error("Ticket not found.", rid, {"to_order_id": ["not found"]})
    else:
        to_table = Table.objects.for_tenant(tenant).filter(pk=data["to_table_id"]).first()
        if to_table is None:
            return _move_error("Table not found.", rid, {"to_table_id": ["not found"]})
    try:
        source, target = move_order_lines(
            tenant=tenant,
            source=source,
            line_ids=list(data["line_ids"]),
            to_order=to_order,
            to_table=to_table,
            actor=request.user,
            request_id=rid or "",
        )
    except ValueError as exc:
        return _move_error(str(exc), rid)
    return Response(
        envelope(
            data={
                "from_order": OrderSerializer(selectors.get_order(tenant, source.id)).data,
                "to_order": OrderSerializer(selectors.get_order(tenant, target.id)).data,
            },
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def parcel(request, order_id):
    """Parcel flag (packing-charge.md): floor roles, no PIN, audited ``order.parcel`` in the
    service. An open bill follows and is re-priced (refused below the amount paid); that
    also needs billing rights (waiters only while ``waiters_can_bill``) → 403
    ``bill_forbidden``, like bill pricing / item discounts."""
    rid = getattr(request, "request_id", None)
    tenant, order, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    data, err = _move_input(request, OrderParcelSerializer, rid)
    if err:
        return err
    try:
        set_order_parcel(
            tenant=tenant,
            order=order,
            is_parcel=data["is_parcel"],
            actor=request.user,
            request_id=rid or "",
            can_change_bills=user_can_create_bills(request.user, tenant),
        )
    except ParcelBillForbidden:
        return bill_permission_denied_response(request)
    except InvoiceNotOpen as exc:  # defensive: only open bills are touched
        return conflict_response(exc, rid)
    except ValueError as exc:
        return _move_error(str(exc), rid)
    order = selectors.get_order(tenant, order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def contact(request, order_id):
    """Parcel contact (takeaway-tokens.md § Parcel contact): the customer's name + phone on an
    open order or one whose bill is still open. Floor roles, like the Parcel chip; audited
    ``order.contact.update`` (no values) in the service. Paid / cancelled / merged → 409
    ``order_closed``."""
    from apps.orders.contact import OrderClosed, set_order_contact

    rid = getattr(request, "request_id", None)
    tenant, order, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    data, err = _move_input(request, OrderContactSerializer, rid)
    if err:
        return err
    try:
        set_order_contact(
            tenant=tenant,
            order=order,
            parcel_name=data.get("parcel_name") or "",
            parcel_phone=data.get("parcel_phone") or "",
            actor=request_actor(request),
            request_id=rid or "",
        )
    except OrderClosed as exc:
        return Response(
            error_envelope(code="order_closed", message=str(exc), request_id=rid),
            status=status.HTTP_409_CONFLICT,
        )
    order = selectors.get_order(tenant, order_id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


# --- quick bill (quick-bill.md) ------------------------------------------------------


def _quick_sale_response(tenant, result_order_id, rid, *, replayed: bool,
                         bill_print_skipped: bool = False, pre_bill_job_id=None):
    """``{order: Order, invoice: Invoice | null}``; 201 for a new sale, 200 for a replay.
    ``meta.bill_print_skipped``: this call's close skipped the bill print (quick-bill.md
    § Printing when a bill is paid); always false for a ``client_uuid`` replay, ``bill`` and
    ``hold``. ``meta.pre_bill_job_id``: ``bill``'s queued pre-bill slip (§ Pre-bill slip),
    null when nothing was queued and on a replay."""
    return Response(
        envelope(
            data=_order_and_bill(tenant, result_order_id),
            request_id=rid,
            meta={
                "replayed": replayed,
                "bill_print_skipped": bool(bill_print_skipped),
                "pre_bill_job_id": str(pre_bill_job_id) if pre_bill_job_id else None,
            },
        ),
        status=status.HTTP_200_OK if replayed else status.HTTP_201_CREATED,
    )


def _order_and_bill(tenant, order_id) -> dict:
    """``{order: Order, invoice: Invoice | null}`` — the order's linked bill (quick sale,
    checkout)."""
    from apps.billing import selectors as billing_selectors
    from apps.billing.serializers import InvoiceSerializer

    order = selectors.get_order(tenant, order_id)
    invoice = None
    if order.invoice_id:
        invoice = billing_selectors.get_invoice(tenant, order.invoice_id)
    return {
        "order": OrderSerializer(order).data,
        "invoice": InvoiceSerializer(invoice).data if invoice is not None else None,
    }


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def quick_sale(request):
    """Counter quick bill: order + lines (+ kitchen, bill, pay, close) in one transaction
    (quick-bill.md). ``pay`` / ``bill`` also need billing rights (403 ``bill_forbidden``).
    A used ``client_uuid`` returns that sale (200, ``meta.replayed``), never a second one."""
    from apps.billing.locking import IdempotencyConflict
    from apps.orders import quick_sale as qs

    rid = getattr(request, "request_id", None)
    tenant, err = _require_tenant(request)
    if err:
        return err
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    data, err = _move_input(request, QuickSaleSerializer, rid)
    if err:
        return err
    if data["action"] in qs.BILLING_ACTIONS:
        bill_err = bill_permission_denied_response(request)
        if bill_err:
            return bill_err

    existing = qs.find_sale(tenant, data.get("client_uuid"))
    if existing is not None:
        return _quick_sale_response(tenant, existing.id, rid, replayed=True)

    try:
        with transaction.atomic():
            result = qs.run_quick_sale(request, tenant=tenant, data=data)
    except qs.QuickSaleReplay as exc:
        return _quick_sale_response(tenant, exc.order.id, rid, replayed=True)
    except qs.QuickSaleNotFound as exc:
        return Response(
            error_envelope(code="not_found", message=str(exc), details=exc.details, request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    except ItemUnavailableError as exc:
        return _item_unavailable(exc, rid)
    except ModifierSelectionError as exc:
        return Response(
            error_envelope(
                code="validation_error",
                message=str(exc),
                details={"modifier_option_ids": [str(exc)]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except qs.TotalChanged as exc:
        return Response(
            error_envelope(
                code="total_changed",
                message=str(exc),
                details={"total": str(exc.total), "expected_total": str(exc.expected_total)},
                request_id=rid,
            ),
            status=status.HTTP_409_CONFLICT,
        )
    except (InvoiceNotOpen, IdempotencyConflict) as exc:
        return conflict_response(exc, rid)
    except qs.QuickSaleBillingError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return _quick_sale_response(
        tenant, result.order.id, rid, replayed=False,
        bill_print_skipped=result.bill_print_skipped,
        pre_bill_job_id=result.pre_bill_job_id,
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def quick_add(request, order_id):
    """Add items to a printed (open) bill: new order lines + the same bill, one transaction
    (quick-bill.md § Add items to a printed bill). Billing rights (403 ``bill_forbidden``);
    409 ``bill_not_open`` / ``split_bill``. Replays only via ``Idempotency-Key``."""
    from apps.billing import selectors as billing_selectors
    from apps.billing.locking import IdempotencyConflict
    from apps.billing.serializers import InvoiceSerializer
    from apps.orders import quick_sale as qs

    rid = getattr(request, "request_id", None)
    tenant, order, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    data, err = _move_input(request, QuickAddSerializer, rid)
    if err:
        return err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    try:
        with transaction.atomic():
            result = qs.run_quick_add(request, tenant=tenant, order=order, data=data)
    except qs.QuickSaleNotFound as exc:
        return Response(
            error_envelope(code="not_found", message=str(exc), details=exc.details, request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    except (qs.BillNotOpen, qs.SplitBill) as exc:
        return Response(
            error_envelope(code=exc.code, message=str(exc), details=exc.details, request_id=rid),
            status=status.HTTP_409_CONFLICT,
        )
    except ItemUnavailableError as exc:
        return _item_unavailable(exc, rid)
    except ModifierSelectionError as exc:
        return Response(
            error_envelope(
                code="validation_error",
                message=str(exc),
                details={"modifier_option_ids": [str(exc)]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except (InvoiceNotOpen, IdempotencyConflict) as exc:
        return conflict_response(exc, rid)
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, result.order.id)
    invoice = billing_selectors.get_invoice(tenant, result.invoice_id)
    return Response(
        envelope(
            data={"order": OrderSerializer(order).data, "invoice": InvoiceSerializer(invoice).data},
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def quick_remove(request, order_id):
    """Take items off a printed (open) bill and its order, one transaction (quick-bill.md
    § Remove items from a printed bill). Billing rights (403 ``bill_forbidden``), manager
    approval ``remove_bill_items`` (403, rolls back); 409 ``bill_not_open`` / ``split_bill`` /
    ``bill_changed``; 400 ``bill_would_be_empty`` / ``line_not_linked`` / ``billing_error``."""
    from apps.billing import selectors as billing_selectors
    from apps.billing.locking import IdempotencyConflict
    from apps.billing.serializers import InvoiceSerializer
    from apps.orders import quick_remove as qr
    from apps.orders import quick_sale as qs

    rid = getattr(request, "request_id", None)
    tenant, order, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    data, err = _move_input(request, QuickRemoveSerializer, rid)
    if err:
        return err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    try:
        with transaction.atomic():
            result = qr.run_quick_remove(request, tenant=tenant, order=order, data=data)
    except (qs.BillNotOpen, qs.SplitBill, qr.BillChanged) as exc:
        return Response(
            error_envelope(code=exc.code, message=str(exc), details=exc.details, request_id=rid),
            status=status.HTTP_409_CONFLICT,
        )
    except qr.RemoveRefused as exc:
        return Response(
            error_envelope(code=exc.code, message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except (InvoiceNotOpen, IdempotencyConflict) as exc:
        return conflict_response(exc, rid)
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, result.order.id)
    invoice = billing_selectors.get_invoice(tenant, result.invoice_id)
    return Response(
        envelope(
            data={"order": OrderSerializer(order).data, "invoice": InvoiceSerializer(invoice).data},
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def cancel_items(request, order_id):
    """Cancel several sent, unbilled dishes together (void-line.md): one reason, one manager
    approval ``void_line`` bound to the order + value, one CANCEL slip per kitchen.
    409 ``order_changed`` when a dish is not as the cashier saw it."""
    from apps.orders import cancel_items as ci

    rid = getattr(request, "request_id", None)
    tenant, order, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    data, err = _move_input(request, CancelItemsSerializer, rid)
    if err:
        return err
    try:
        with transaction.atomic():
            order = ci.cancel_items(request, tenant=tenant, order=order, data=data)
    except ci.OrderChanged as exc:
        return Response(
            error_envelope(code=exc.code, message=str(exc), details=exc.details, request_id=rid),
            status=status.HTTP_409_CONFLICT,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, order.id)
    return Response(envelope(data=OrderSerializer(order).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def quick_edit(request, order_id):
    """Add and take off items on a printed (open) bill in one transaction (quick-bill.md
    § Edit items on a printed bill): quick-add for ``add``, then quick-remove for ``remove``,
    one updated pre-bill. Billing rights (403 ``bill_forbidden``); manager approval
    ``remove_bill_items`` when something comes off (403, rolls back the adds too); the errors
    of both endpoints. Replays only via ``Idempotency-Key``."""
    from apps.billing import selectors as billing_selectors
    from apps.billing.locking import IdempotencyConflict
    from apps.billing.serializers import InvoiceSerializer
    from apps.orders import quick_remove as qr
    from apps.orders import quick_sale as qs
    from apps.orders.quick_edit import run_quick_edit

    rid = getattr(request, "request_id", None)
    tenant, order, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    data, err = _move_input(request, QuickEditSerializer, rid)
    if err:
        return err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    try:
        with transaction.atomic():
            result = run_quick_edit(request, tenant=tenant, order=order, data=data)
    except qs.QuickSaleNotFound as exc:
        return Response(
            error_envelope(code="not_found", message=str(exc), details=exc.details, request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    except (qs.BillNotOpen, qs.SplitBill, qr.BillChanged) as exc:
        return Response(
            error_envelope(code=exc.code, message=str(exc), details=exc.details, request_id=rid),
            status=status.HTTP_409_CONFLICT,
        )
    except ItemUnavailableError as exc:
        return _item_unavailable(exc, rid)
    except ModifierSelectionError as exc:
        return Response(
            error_envelope(
                code="validation_error",
                message=str(exc),
                details={"modifier_option_ids": [str(exc)]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except qr.RemoveRefused as exc:
        return Response(
            error_envelope(code=exc.code, message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except (InvoiceNotOpen, IdempotencyConflict) as exc:
        return conflict_response(exc, rid)
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    order = selectors.get_order(tenant, result.order.id)
    invoice = billing_selectors.get_invoice(tenant, result.invoice_id)
    return Response(
        envelope(
            data={"order": OrderSerializer(order).data, "invoice": InvoiceSerializer(invoice).data},
            request_id=rid,
            meta={
                "pre_bill_job_id": str(result.pre_bill_job_id) if result.pre_bill_job_id else None,
            },
        )
    )


# --- open orders screen (quick-bill.md § Open orders screen) ---------------------------


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.ORDERS_READ)])
def open_orders(request):
    """Open orders of the request branch with no bill yet, newest first, max 100, each with
    its ``bill_preview`` (the bill it would make now). A fixed number of queries."""
    from apps.orders.open_orders import bill_previews

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    rows = selectors.open_orders_without_bill(tenant, branch=getattr(request, "branch", None))
    previews = bill_previews(tenant, rows)
    for order in rows:
        order.bill_preview = previews[order.id]
    return Response(
        envelope(
            data=OpenOrderSerializer(rows, many=True).data,
            request_id=rid,
            meta={"count": len(rows), "limit": selectors.OPEN_ORDERS_CAP},
        )
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.ORDERS_READ)])
def bill_preview(request, order_id):
    """The bill ``POST /orders/<id>/bill/`` would make now from the order's unbilled lines, or
    ``null`` (nothing unbilled / closed order). Scoped like ``order_detail`` (this shop, any
    branch); 404 otherwise (quick-bill.md § Bill preview and table totals)."""
    from apps.orders.open_orders import order_bill_preview

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    order = selectors.order_for_bill_preview(tenant, order_id)
    if order is None:
        return Response(
            error_envelope(code="not_found", message="Order not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    preview = order_bill_preview(tenant, order)
    return Response(
        envelope(
            data=BillPreviewSerializer(preview).data if preview is not None else None,
            request_id=rid,
        )
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.ORDERS_READ)])
def order_totals(request):
    """Per active order of the request branch (newest first, max 100): ``unbilled_total`` and
    the open bills' ``bill_due``. A fixed number of queries (quick-bill.md § Bill preview and
    table totals)."""
    from apps.orders.open_orders import order_totals as totals_rows

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    rows = totals_rows(
        tenant,
        selectors.active_orders_for_totals(tenant, branch=getattr(request, "branch", None)),
    )
    return Response(
        envelope(
            data=OrderTotalsSerializer(rows, many=True).data,
            request_id=rid,
            meta={"count": len(rows), "limit": selectors.OPEN_ORDERS_CAP},
        )
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def checkout(request, order_id):
    """Bill (``bill``) or bill + pay + close (``pay``) an existing order in one transaction
    (quick-bill.md § Open orders screen). Order 404 → body 400 → billing rights 403
    (``bill_forbidden``); 409 ``already_billed`` / ``total_changed``. Replays only via
    ``Idempotency-Key``."""
    from apps.billing.locking import IdempotencyConflict
    from apps.orders import open_orders as oo
    from apps.orders import quick_sale as qs

    rid = getattr(request, "request_id", None)
    tenant, order, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    data, err = _move_input(request, CheckoutSerializer, rid)
    if err:
        return err
    bill_err = bill_permission_denied_response(request)
    if bill_err:
        return bill_err

    try:
        with transaction.atomic():
            result = oo.run_checkout(request, tenant=tenant, order=order, data=data)
    except oo.AlreadyBilled as exc:
        return Response(
            error_envelope(code=exc.code, message=str(exc), details=exc.details, request_id=rid),
            status=status.HTTP_409_CONFLICT,
        )
    except qs.TotalChanged as exc:
        return Response(
            error_envelope(
                code="total_changed",
                message=str(exc),
                details={"total": str(exc.total), "expected_total": str(exc.expected_total)},
                request_id=rid,
            ),
            status=status.HTTP_409_CONFLICT,
        )
    except (InvoiceNotOpen, IdempotencyConflict) as exc:
        return conflict_response(exc, rid)
    except qs.QuickSaleBillingError as exc:
        return Response(
            error_envelope(code="billing_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="order_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(
            data=_order_and_bill(tenant, result.order.id),
            request_id=rid,
            meta={"bill_print_skipped": bool(result.bill_print_skipped)},
        )
    )


# --- waiter rings (waiter-rings.md) ----------------------------------------------------


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.ORDERS_READ)])
def rings(request):
    """The shop's ring settings and the signed-in user's due rings (waiter-rings.md § 5)."""
    rid = getattr(request, "request_id", None)
    tenant, err = _require_tenant(request)
    if err:
        return err
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    return Response(envelope(data=ring_feed(tenant=tenant, user=request.user), request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ORDERS_WRITE)])
@idempotent
def served(request, order_id):
    """Served / parcel Given (waiter-rings.md § 3): every sent dish → served, ``served_at``."""
    rid = getattr(request, "request_id", None)
    tenant, order, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    try:
        mark_served(tenant=tenant, order=order)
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
def ring(request, order_id):
    """Snooze the order's ring ``{snooze_minutes}`` or close it ``{done: true}`` (§ 4)."""
    rid = getattr(request, "request_id", None)
    tenant, order, err = _move_order_or_error(request, order_id, rid)
    if err:
        return err
    body = request.data if isinstance(request.data, dict) else {}
    snooze, done = body.get("snooze_minutes"), body.get("done")
    if done is True and snooze is None:
        data = set_ring(tenant=tenant, order=order, done=True)
    elif (
        done is None
        and isinstance(snooze, int)
        and not isinstance(snooze, bool)
        and SNOOZE_MIN <= snooze <= SNOOZE_MAX
    ):
        data = set_ring(tenant=tenant, order=order, snooze_minutes=snooze)
    else:
        message = f"Send snooze_minutes ({SNOOZE_MIN}–{SNOOZE_MAX}) or done: true"
        field = "done" if "done" in body else "snooze_minutes"
        return Response(
            error_envelope(
                code="validation_error", message=message, details={field: message}, request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=data, request_id=rid))
