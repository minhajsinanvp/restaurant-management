"""Onboarding checklist API — docs/v2/types/onboarding.md."""
from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.core.models import User
from apps.core.onboarding_services import (
    build_onboarding_status,
    dismiss_onboarding,
    restore_onboarding,
)
from apps.core.permissions import IsTenantMember, tenant_permission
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


def _require_manager(request, rid):
    err = _require_auth(request, rid)
    if err:
        return err
    if request.user.role not in (
        User.Role.OWNER,
        User.Role.MANAGER,
    ):
        return Response(
            error_envelope(
                code="forbidden",
                message="Owner or manager required",
                request_id=rid,
            ),
            status=status.HTTP_403_FORBIDDEN,
        )
    return None


@api_view(["GET"])
@permission_classes([IsTenantMember])
def onboarding_status(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    data = build_onboarding_status(tenant)
    return Response(envelope(data=data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ONBOARDING_WRITE)])
def onboarding_dismiss(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_manager(request, rid)
    if auth_err:
        return auth_err
    dismiss_onboarding(tenant)
    data = build_onboarding_status(tenant)
    return Response(envelope(data=data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.ONBOARDING_WRITE)])
def onboarding_restore(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_manager(request, rid)
    if auth_err:
        return auth_err
    restore_onboarding(tenant)
    data = build_onboarding_status(tenant)
    return Response(envelope(data=data, request_id=rid))
