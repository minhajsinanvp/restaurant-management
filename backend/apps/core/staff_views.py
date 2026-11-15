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
    create_no_login_staff,
    create_staff_user,
    list_staff,
    set_sign_in,
    set_staff_active,
    set_staff_password,
    update_staff_user,
)
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap


class _ProfileFields(serializers.Serializer):
    """Name / phone / job (staff.md § Staff with no login); checked in ``clean_profile``."""

    full_name = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    phone = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    job_title = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)


class StaffCreateSerializer(_ProfileFields):
    username = serializers.CharField(required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    password = serializers.CharField(min_length=8, write_only=True)
    role = serializers.ChoiceField(choices=User.Role.choices)


class StaffNoLoginSerializer(_ProfileFields):
    can_sign_in = serializers.BooleanField()


class StaffSignInSerializer(serializers.Serializer):
    can_sign_in = serializers.BooleanField()
    username = serializers.CharField(required=False, allow_blank=True)
    password = serializers.CharField(required=False, allow_blank=True, write_only=True)
    role = serializers.ChoiceField(choices=User.Role.choices, required=False)

    def validate(self, attrs):
        if attrs["can_sign_in"]:
            errors = {}
            if not (attrs.get("username") or "").strip():
                errors["username"] = ["This field is required."]
            if len(attrs.get("password") or "") < 8:
                errors["password"] = ["Ensure this field has at least 8 characters."]
            if not attrs.get("role"):
                errors["role"] = ["This field is required."]
            if errors:
                raise serializers.ValidationError(errors)
        return attrs


class StaffActiveSerializer(serializers.Serializer):
    is_active = serializers.BooleanField()


class StaffPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(min_length=8, write_only=True)


class StaffUpdateSerializer(_ProfileFields):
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

    if request.data.get("can_sign_in") in (False, "false", "False", 0, "0"):
        # staff.md § Staff with no login: name / phone / job only.
        ser = StaffNoLoginSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            user = create_no_login_staff(
                tenant=tenant,
                actor=request.user,
                full_name=ser.validated_data.get("full_name") or "",
                phone=ser.validated_data.get("phone") or "",
                job_title=ser.validated_data.get("job_title") or "",
            )
        except ValueError as exc:
            return Response(
                error_envelope(code="staff_error", message=str(exc), request_id=rid),
                status=status.HTTP_400_BAD_REQUEST,
            )
        audit_request(
            request, action="staff.create", object_type="User", object_id=user.id,
            payload={
                "login_name": user.login_name, "role": user.role, "can_sign_in": False,
                "full_name": user.full_name, "job_title": user.job_title,
            },
        )
        return Response(
            envelope(data=UserSerializer(user).data, request_id=rid),
            status=status.HTTP_201_CREATED,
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
            full_name=ser.validated_data.get("full_name"),
            phone=ser.validated_data.get("phone"),
            job_title=ser.validated_data.get("job_title"),
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="staff_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    audit_request(
        request, action="staff.create", object_type="User", object_id=user.id,
        payload={
            "login_name": user.login_name, "role": user.role,
            **({"full_name": user.full_name} if user.full_name else {}),
            **({"job_title": user.job_title} if user.job_title else {}),
        },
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
    before = _edit_fields(target)
    try:
        user = update_staff_user(
            tenant=tenant,
            actor=request.user,
            user=target,
            username=ser.validated_data.get("username"),
            role=ser.validated_data.get("role"),
            full_name=ser.validated_data.get("full_name"),
            phone=ser.validated_data.get("phone"),
            job_title=ser.validated_data.get("job_title"),
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="staff_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    audit_request(
        request, action="staff.update", object_type="User", object_id=user.id,
        payload={"login_name": user.login_name, "role": user.role},
        before=before, after=_edit_fields(user),
        only_if_changed=True,
    )
    return Response(envelope(data=UserSerializer(user).data, request_id=rid))


def _edit_fields(user: User) -> dict:
    return {
        "login_name": user.login_name,
        "role": user.role,
        "full_name": user.full_name,
        "phone": user.phone,
        "job_title": user.job_title,
    }


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.STAFF_MANAGE, write=Cap.STAFF_MANAGE)])
def staff_sign_in(request, user_id):
    """Give / remove a login — staff.md § Staff with no login."""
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

    ser = StaffSignInSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        user = set_sign_in(
            tenant=tenant,
            actor=request.user,
            user=target,
            can_sign_in=data["can_sign_in"],
            username=data.get("username") or "",
            password=data.get("password") or "",
            role=data.get("role") or "",
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="staff_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    payload = {"login_name": user.login_name, "can_sign_in": user.can_sign_in}
    if user.can_sign_in:
        payload.update(username=user.login_name, role=user.role)
    audit_request(
        request, action="staff.sign_in.update", object_type="User", object_id=user.id,
        payload=payload,
    )
    return Response(envelope(data=UserSerializer(user).data, request_id=rid))
