"""Tax profile HTTP API — docs/v2/types/tax-profile.md."""
from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.services import audit_request, snapshot
from apps.core.exceptions import envelope, error_envelope
from apps.core.models import TaxProfile
from apps.core.tax_services import (
    create_tax_profile,
    set_default_tax_profile,
    update_tax_profile,
)
from rest_framework import serializers
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap


class TaxProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaxProfile
        fields = (
            "id",
            "code",
            "name",
            "rate_percent",
            "split_halves",
            "is_default",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class TaxProfileCreateSerializer(serializers.Serializer):
    code = serializers.SlugField(max_length=64)
    name = serializers.CharField(max_length=128)
    rate_percent = serializers.DecimalField(max_digits=5, decimal_places=2)
    split_halves = serializers.BooleanField(required=False, default=True)
    set_default = serializers.BooleanField(required=False, default=False)


class TaxProfileUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128, required=False)
    rate_percent = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False
    )
    split_halves = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)


_TAX_AUDIT_FIELDS = ("code", "name", "rate_percent", "split_halves", "is_default", "is_active")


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
@permission_classes([tenant_permission(write=Cap.TAX_WRITE)])
def tax_profiles(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        qs = TaxProfile.objects.for_tenant(tenant)
        if request.query_params.get("all") != "1":
            qs = qs.filter(is_active=True)
        return Response(
            envelope(data=TaxProfileSerializer(qs, many=True).data, request_id=rid)
        )

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    ser = TaxProfileCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        profile = create_tax_profile(tenant=tenant, **ser.validated_data)
    except ValueError as exc:
        return Response(
            error_envelope(code="tax_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except Exception as exc:
        if "unique" in str(exc).lower():
            return Response(
                error_envelope(
                    code="tax_error", message="Tax profile code already exists", request_id=rid
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        raise
    audit_request(
        request, action="tax_profile.create", object_type="TaxProfile", object_id=profile.id,
        payload=snapshot(profile, _TAX_AUDIT_FIELDS),
    )
    return Response(
        envelope(data=TaxProfileSerializer(profile).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH"])
@permission_classes([tenant_permission(write=Cap.TAX_WRITE)])
def tax_profile_detail(request, profile_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    profile = TaxProfile.objects.for_tenant(tenant).filter(pk=profile_id).first()
    if profile is None:
        return Response(
            error_envelope(code="not_found", message="Tax profile not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    ser = TaxProfileUpdateSerializer(data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    before = snapshot(profile, _TAX_AUDIT_FIELDS)
    try:
        profile = update_tax_profile(tenant=tenant, profile=profile, **ser.validated_data)
    except ValueError as exc:
        return Response(
            error_envelope(code="tax_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    audit_request(
        request, action="tax_profile.update", object_type="TaxProfile", object_id=profile.id,
        payload={"code": profile.code}, before=before,
        after=snapshot(profile, _TAX_AUDIT_FIELDS), only_if_changed=True,
    )
    return Response(envelope(data=TaxProfileSerializer(profile).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.TAX_WRITE)])
def tax_profile_set_default(request, profile_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    profile = TaxProfile.objects.for_tenant(tenant).filter(pk=profile_id).first()
    if profile is None:
        return Response(
            error_envelope(code="not_found", message="Tax profile not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        profile = set_default_tax_profile(tenant=tenant, profile=profile)
    except ValueError as exc:
        return Response(
            error_envelope(code="tax_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    audit_request(
        request, action="tax_profile.set_default", object_type="TaxProfile",
        object_id=profile.id, payload={"code": profile.code},
    )
    return Response(envelope(data=TaxProfileSerializer(profile).data, request_id=rid))
