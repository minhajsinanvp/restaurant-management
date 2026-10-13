from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.branch_serializers import (
    BranchCreateSerializer,
    BranchSerializer,
    BranchUpdateSerializer,
)
from apps.core.branch_services import (
    create_branch,
    list_branches,
    set_default_branch,
    update_branch,
)
from apps.core.exceptions import envelope, error_envelope
from apps.core.models import Branch
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap
from apps.core.shop_profile import ProfileValidationError, clean_branch_legal


def _legal_error(exc: ProfileValidationError, rid):
    return Response(
        error_envelope(
            code="validation_error", message=str(exc), details=exc.errors, request_id=rid
        ),
        status=status.HTTP_400_BAD_REQUEST,
    )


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
@permission_classes([tenant_permission(write=Cap.BRANCH_WRITE)])
def branches(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        active_only = request.query_params.get("all") != "1"
        qs = list_branches(tenant, active_only=active_only)
        return Response(
            envelope(data=BranchSerializer(qs, many=True).data, request_id=rid)
        )

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    ser = BranchCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        legal = clean_branch_legal(tenant=tenant, branch=None, data=data)
    except ProfileValidationError as exc:
        return _legal_error(exc, rid)
    try:
        branch = create_branch(
            tenant=tenant,
            code=data["code"],
            name=data.get("name", ""),
            address=data.get("address", ""),
            make_default=data.get("make_default", False),
        )
        if legal:
            branch = update_branch(tenant=tenant, branch=branch, fields=legal)
    except ValueError as exc:
        return Response(
            error_envelope(code="branch_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(data=BranchSerializer(branch).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET", "PATCH"])
@permission_classes([tenant_permission(write=Cap.BRANCH_WRITE)])
def branch_detail(request, branch_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    try:
        branch = Branch.objects.get(pk=branch_id, tenant=tenant)
    except Branch.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="Branch not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        return Response(envelope(data=BranchSerializer(branch).data, request_id=rid))

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    ser = BranchUpdateSerializer(data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    fields = dict(ser.validated_data)
    try:
        fields.update(clean_branch_legal(tenant=tenant, branch=branch, data=fields))
    except ProfileValidationError as exc:
        return _legal_error(exc, rid)
    try:
        branch = update_branch(tenant=tenant, branch=branch, fields=fields)
    except ValueError as exc:
        return Response(
            error_envelope(code="branch_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=BranchSerializer(branch).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.BRANCH_WRITE)])
def branch_set_default(request, branch_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    try:
        branch = Branch.objects.get(pk=branch_id, tenant=tenant)
    except Branch.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="Branch not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        branch = set_default_branch(tenant=tenant, branch=branch)
    except ValueError as exc:
        return Response(
            error_envelope(code="branch_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=BranchSerializer(branch).data, request_id=rid))
