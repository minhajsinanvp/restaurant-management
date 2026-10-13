from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import envelope, error_envelope
from apps.core.models import User
from apps.core.permissions import HasPlanFeature, IsTenantMember, tenant_permission
from apps.core.selectors import list_enabled_features
from apps.core.serializers import TenantSerializer
from apps.core.roles import Cap


@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    return Response(
        envelope(
            data={"service": "meelmate-api", "product": "MeelMate"},
            request_id=getattr(request, "request_id", None),
        )
    )


@api_view(["GET"])
@permission_classes([IsTenantMember])
def me_tenant(request):
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        return Response(
            envelope(data=None, request_id=getattr(request, "request_id", None)),
            status=404,
        )
    data = TenantSerializer(tenant).data
    data["features"] = list_enabled_features(tenant)
    from apps.core.branch_serializers import BranchSerializer
    from apps.core.branch_services import list_branches

    data["branches"] = BranchSerializer(
        list_branches(tenant, active_only=True), many=True
    ).data
    branch = getattr(request, "branch", None)
    data["current_branch"] = BranchSerializer(branch).data if branch else None
    return Response(envelope(data=data, request_id=getattr(request, "request_id", None)))


@api_view(["GET", "PATCH"])
@permission_classes([tenant_permission(write=Cap.SHOP_SETTINGS_WRITE)])
def tenant_settings(request):
    """Shop prefs readable by any authed staff; writable by owner/manager."""
    tenant = getattr(request, "tenant", None)
    rid = getattr(request, "request_id", None)
    if tenant is None:
        return Response(
            error_envelope(
                code="tenant_required",
                message="X-Tenant-Slug header required",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    if request.method == "GET":
        return Response(
            envelope(
                data={"waiters_can_bill": bool(tenant.waiters_can_bill)},
                request_id=rid,
            )
        )

    if request.user.role not in (User.Role.OWNER, User.Role.MANAGER):
        return Response(
            error_envelope(
                code="forbidden",
                message="Only owner or manager can change shop settings",
                request_id=rid,
            ),
            status=status.HTTP_403_FORBIDDEN,
        )

    if "waiters_can_bill" not in (request.data or {}):
        return Response(
            error_envelope(
                code="validation_error",
                message="waiters_can_bill required",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    raw = request.data.get("waiters_can_bill")
    if not isinstance(raw, bool):
        return Response(
            error_envelope(
                code="validation_error",
                message="waiters_can_bill must be a boolean",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    tenant.waiters_can_bill = raw
    tenant.save(update_fields=["waiters_can_bill"])
    return Response(
        envelope(
            data={"waiters_can_bill": bool(tenant.waiters_can_bill)},
            request_id=rid,
        )
    )


class FeatureProbeView(APIView):
    """Example gated endpoint — requires plan feature billing.pos."""

    permission_classes = [IsTenantMember, HasPlanFeature]
    required_feature = "billing.pos"

    def get(self, request):
        return Response(
            envelope(
                data={"feature": self.required_feature},
                request_id=getattr(request, "request_id", None),
            )
        )
