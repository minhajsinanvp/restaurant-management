from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.tables import selectors
from apps.tables.models import Table
from apps.tables.serializers import (
    ReservationCreateSerializer,
    ReservationSerializer,
    ReservationStatusSerializer,
    TableCreateSerializer,
    TableSerializer,
    TableStatusSerializer,
    TableUpdateSerializer,
)
from apps.tables.services import (
    create_reservation,
    create_table,
    deactivate_table,
    set_reservation_status,
    set_table_status,
    update_table,
)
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
@permission_classes([tenant_permission(read=Cap.FLOOR_READ, write=Cap.TABLE_CONFIGURE)])
def tables_list(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        qs = selectors.list_tables(tenant, branch=getattr(request, "branch", None))
        return Response(
            envelope(data=TableSerializer(qs, many=True).data, request_id=rid)
        )

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    ser = TableCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        table = create_table(
            tenant=tenant,
            branch=getattr(request, "branch", None),
            **ser.validated_data,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="table_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(data=TableSerializer(table).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH", "DELETE"])
@permission_classes([tenant_permission(read=Cap.FLOOR_READ, write=Cap.TABLE_CONFIGURE)])
def table_detail(request, table_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    try:
        table = Table.objects.for_tenant(tenant).get(pk=table_id)
    except Table.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="Table not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "DELETE":
        try:
            table = deactivate_table(tenant=tenant, table=table)
        except ValueError as exc:
            return Response(
                error_envelope(code="table_error", message=str(exc), request_id=rid),
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(envelope(data=TableSerializer(table).data, request_id=rid))

    ser = TableUpdateSerializer(data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    if not ser.validated_data:
        return Response(
            error_envelope(
                code="validation_error", message="No fields to update", request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        table = update_table(
            tenant=tenant, table=table, fields=dict(ser.validated_data)
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="table_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=TableSerializer(table).data, request_id=rid))


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.FLOOR_READ)])
def floor(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    snap = selectors.floor_snapshot(tenant, branch=getattr(request, "branch", None))
    data = [
        {
            "table": TableSerializer(row["table"]).data,
            "current_order_id": row["current_order_id"],
            "current_order_number": row["current_order_number"],
            "joined_with": row["joined_with"],
            "is_linked": row["is_linked"],
        }
        for row in snap
    ]
    return Response(
        envelope(data=data, request_id=getattr(request, "request_id", None))
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.TABLE_OPERATE)])
def table_status(request, table_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    try:
        table = Table.objects.for_tenant(tenant).get(pk=table_id)
    except Table.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="Table not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    ser = TableStatusSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        set_table_status(tenant=tenant, table=table, status=ser.validated_data["status"])
    except ValueError as exc:
        return Response(
            error_envelope(code="table_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=TableSerializer(table).data, request_id=rid))


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.RESERVATIONS, write=Cap.RESERVATIONS)])
def reservations(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        from datetime import date

        date_from = date_to = None
        try:
            if request.query_params.get("from"):
                date_from = date.fromisoformat(request.query_params["from"])
            if request.query_params.get("to"):
                date_to = date.fromisoformat(request.query_params["to"])
            qs = selectors.list_reservations(
                tenant,
                status=request.query_params.get("status") or None,
                date_from=date_from,
                date_to=date_to,
                branch=getattr(request, "branch", None),
            )
        except ValueError as exc:
            return Response(
                error_envelope(code="table_error", message=str(exc), request_id=rid),
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            envelope(data=ReservationSerializer(qs, many=True).data, request_id=rid)
        )

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    ser = ReservationCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    table = None
    if data.get("table_id"):
        try:
            table = Table.objects.for_tenant(tenant).get(pk=data["table_id"])
        except Table.DoesNotExist:
            return Response(
                error_envelope(code="not_found", message="Table not found", request_id=rid),
                status=status.HTTP_404_NOT_FOUND,
            )
    try:
        res = create_reservation(
            tenant=tenant,
            guest_name=data["guest_name"],
            party_size=data.get("party_size", 2),
            starts_at=data.get("starts_at"),
            table=table,
            notes=data.get("notes", ""),
            branch=getattr(request, "branch", None),
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="table_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    res = selectors.list_reservations(tenant).get(pk=res.pk)
    return Response(
        envelope(data=ReservationSerializer(res).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.RESERVATIONS)])
def reservation_status(request, reservation_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    res = (
        selectors.list_reservations(tenant).filter(pk=reservation_id).first()
    )
    if res is None:
        return Response(
            error_envelope(
                code="not_found", message="Reservation not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )

    ser = ReservationStatusSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        res = set_reservation_status(
            tenant=tenant, reservation=res, status=ser.validated_data["status"]
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="table_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    res = selectors.list_reservations(tenant).get(pk=res.pk)
    return Response(envelope(data=ReservationSerializer(res).data, request_id=rid))
