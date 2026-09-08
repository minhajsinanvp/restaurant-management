from __future__ import annotations

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import envelope
from apps.core.permissions import HasPlanFeature
from apps.core.selectors import list_enabled_features
from apps.core.serializers import TenantSerializer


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
@permission_classes([AllowAny])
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


class FeatureProbeView(APIView):
    """Example gated endpoint — requires plan feature billing.pos."""

    permission_classes = [IsAuthenticated, HasPlanFeature]
    required_feature = "billing.pos"

    def get(self, request):
        return Response(
            envelope(
                data={"feature": self.required_feature},
                request_id=getattr(request, "request_id", None),
            )
        )
