"""Staff list / create / activate — see docs/v2/types/staff.md."""
from __future__ import annotations

from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.services import audit_request
from apps.core.exceptions import envelope, error_envelope
from apps.core.models import User
from apps.core.serializers import UserSerializer
from apps.core.staff_services import (
    create_staff_user,
    list_staff,
    set_staff_active,
    set_staff_password,
    update_staff_user,
)
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap


class StaffCreateSerializer(serializers.Serializer):
    username = serializers.CharField(required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    password = serializers.CharField(min_length=8, write_only=True)
    role = serializers.ChoiceField(choices=User.Role.choices)


class StaffActiveSerializer(serializers.Serializer):
    is_active = serializers.BooleanField()


class StaffPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(min_length=8, write_only=True)


class StaffUpdateSerializer(serializers.Serializer):
    username = serializers.CharField(required=False)
    role = serializers.ChoiceField(choices=User.Role.choices, required=False)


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
@permission_classes([tenant_permission(read=Cap.STAFF_MANAGE, write=Cap.STAFF_MANAGE)])
def staff_list(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    if request.method == "GET":
        qs = list_staff(tenant=tenant)
        return Response(
            envelope(data=UserSerializer(qs, many=True).data, request_id=rid)
        )

    ser = StaffCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        user = create_staff_user(
            tenant=tenant,
            actor=request.user,
            username=ser.validated_data.get("username") or "",
            email=ser.validated_data.get("email") or "",
            password=ser.validated_data["password"],
            role=ser.validated_data["role"],
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="staff_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    audit_request(
        request, action="staff.create", object_type="User", object_id=user.id,
        payload={"login_name": user.login_name, "role": user.role},
    )
    return Response(
        envelope(data=UserSerializer(user).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.STAFF_MANAGE, write=Cap.STAFF_MANAGE)])
def staff_active(request, user_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    try:
        target = User.objects.get(pk=user_id, tenant=tenant)
    except User.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="User not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    ser = StaffActiveSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    was_active = target.is_active
    try:
        user = set_staff_active(
            tenant=tenant,
            actor=request.user,
            user=target,
            is_active=ser.validated_data["is_active"],
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="staff_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    audit_request(
        request, action="staff.activate" if user.is_active else "staff.deactivate",
        object_type="User", object_id=user.id,
        payload={"login_name": user.login_name, "role": user.role},
        before={"is_active": str(was_active)}, after={"is_active": str(user.is_active)},
    )
    return Response(envelope(data=UserSerializer(user).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.STAFF_MANAGE, write=Cap.STAFF_MANAGE)])
def staff_password(request, user_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    try:
        target = User.objects.get(pk=user_id, tenant=tenant)
    except User.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="User not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    ser = StaffPasswordSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        user = set_staff_password(
            tenant=tenant,
            actor=request.user,
            user=target,
            password=ser.validated_data["password"],
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="staff_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    audit_request(
        request, action="staff.password_reset", object_type="User", object_id=user.id,
        payload={"login_name": user.login_name, "role": user.role},
    )
    return Response(envelope(data=UserSerializer(user).data, request_id=rid))


@api_view(["PATCH"])
@permission_classes([tenant_permission(read=Cap.STAFF_MANAGE, write=Cap.STAFF_MANAGE)])
def staff_detail(request, user_id):
    """Edit sign-in name and/or role — staff.md "Edit"."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    try:
        target = User.objects.get(pk=user_id, tenant=tenant)
    except User.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="User not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    ser = StaffUpdateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    before = {"login_name": target.login_name, "role": target.role}
    try:
        user = update_staff_user(
            tenant=tenant,
            actor=request.user,
            user=target,
            username=ser.validated_data.get("username"),
            role=ser.validated_data.get("role"),
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="staff_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    audit_request(
        request, action="staff.update", object_type="User", object_id=user.id,
        payload={"login_name": user.login_name, "role": user.role},
        before=before, after={"login_name": user.login_name, "role": user.role},
        only_if_changed=True,
    )
    return Response(envelope(data=UserSerializer(user).data, request_id=rid))
