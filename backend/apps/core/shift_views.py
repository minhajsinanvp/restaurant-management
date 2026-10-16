"""Staff shifts HTTP API — docs/v2/types/staff-shifts.md."""
from __future__ import annotations

from datetime import date

from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.core.models import StaffShift, User
from apps.core.shift_services import (
    clock_in,
    clock_out,
    get_open_shift,
    list_shifts,
    shift_duration_seconds,
)
from apps.core.permissions import IsTenantMember
from apps.core.roles import Cap, user_has


class StaffShiftSerializer(serializers.ModelSerializer):
    user_email = serializers.CharField(source="user.email", read_only=True)
    user_username = serializers.CharField(source="user.login_name", read_only=True)
    user_role = serializers.CharField(source="user.role", read_only=True)
    is_open = serializers.SerializerMethodField()
    duration_seconds = serializers.SerializerMethodField()

    class Meta:
        model = StaffShift
        fields = (
            "id",
            "user",
            "user_email",
            "user_username",
            "user_role",
            "clocked_in_at",
            "clocked_out_at",
            "source",
            "note",
            "is_open",
            "duration_seconds",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_is_open(self, obj: StaffShift) -> bool:
        return obj.clocked_out_at is None

    def get_duration_seconds(self, obj: StaffShift) -> int | None:
        return shift_duration_seconds(obj)


class ClockNoteSerializer(serializers.Serializer):
    note = serializers.CharField(required=False, allow_blank=True, default="")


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


def _can_list_all(user: User) -> bool:
    return user_has(user, Cap.SHIFTS_READ_ALL)


@api_view(["GET"])
@permission_classes([IsTenantMember])
def shift_me(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    shift = get_open_shift(tenant=tenant, user=request.user)
    data = StaffShiftSerializer(shift).data if shift else None
    return Response(envelope(data=data, request_id=rid))


@api_view(["POST"])
@permission_classes([IsTenantMember])
def shift_clock_in(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    ser = ClockNoteSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        shift = clock_in(
            tenant=tenant,
            user=request.user,
            note=ser.validated_data.get("note", ""),
            branch=getattr(request, "branch", None),
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="shift_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(data=StaffShiftSerializer(shift).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@permission_classes([IsTenantMember])
def shift_clock_out(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    ser = ClockNoteSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        shift = clock_out(
            tenant=tenant, user=request.user, note=ser.validated_data.get("note", "")
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="shift_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=StaffShiftSerializer(shift).data, request_id=rid))


@api_view(["GET"])
@permission_classes([IsTenantMember])
def shifts_list(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    mine = request.query_params.get("mine", "1") != "0"
    open_only = request.query_params.get("open") == "1"
    date_from_s = request.query_params.get("from")
    date_to_s = request.query_params.get("to")

    filter_user = request.user
    if not mine:
        if not _can_list_all(request.user):
            return Response(
                error_envelope(
                    code="forbidden",
                    message="Only owner/manager can list all shifts",
                    request_id=rid,
                ),
                status=status.HTTP_403_FORBIDDEN,
            )
        filter_user = None

    date_from = date_to = None
    try:
        if date_from_s:
            date_from = date.fromisoformat(date_from_s)
        if date_to_s:
            date_to = date.fromisoformat(date_to_s)
        qs = list_shifts(
            tenant=tenant,
            user=filter_user,
            open_only=open_only,
            date_from=date_from,
            date_to=date_to,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="shift_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    # Newest 100 by default; opt-in ?limit=&offset= (api-envelope.md).
    from apps.core.pagination import PaginationError, paginate

    try:
        rows, meta = paginate(qs, request.query_params, cap=100)
    except PaginationError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    return Response(
        envelope(data=StaffShiftSerializer(rows, many=True).data, request_id=rid, meta=meta)
    )
