from rest_framework import serializers, viewsets
from rest_framework.permissions import IsAuthenticated

from apps.accounts.permissions import IsTenantAdmin
from apps.tenants.models import AuditLog
from apps.tenants.viewsets import get_request_tenant


class TenantAuditLogSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.name", read_only=True, allow_null=True)
    user_username = serializers.CharField(source="user.username", read_only=True, allow_null=True)

    class Meta:
        model = AuditLog
        fields = (
            "id",
            "action",
            "message",
            "resource_type",
            "resource_id",
            "metadata",
            "ip_address",
            "created_at",
            "user_name",
            "user_username",
        )


class TenantAuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """Shop admin: activity for this restaurant only."""

    permission_classes = [IsAuthenticated, IsTenantAdmin]
    serializer_class = TenantAuditLogSerializer
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        tenant = get_request_tenant(self.request)
        if tenant is None:
            return AuditLog.objects.none()
        qs = AuditLog.objects.filter(tenant=tenant).select_related("user")
        action = self.request.query_params.get("action")
        if action:
            qs = qs.filter(action__startswith=action)
        return qs
