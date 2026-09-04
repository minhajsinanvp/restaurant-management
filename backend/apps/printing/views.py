from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsTenantAdmin
from apps.accounts.views import StaffCreateSerializer, UserSerializer
from apps.printing.models import Printer
from apps.tenants.logging import log_action
from apps.tenants.viewsets import TenantScopedViewSet, get_request_tenant


class PrinterSerializer(serializers.ModelSerializer):
    class Meta:
        model = Printer
        fields = ("id", "name", "host", "port", "is_active", "created_at", "updated_at")
        read_only_fields = ("id", "created_at", "updated_at")


class PrinterViewSet(TenantScopedViewSet):
    queryset = Printer.objects.all()
    serializer_class = PrinterSerializer
    permission_classes = [IsTenantAdmin]

    @staticmethod
    def test_print(printer: Printer):
        print(f"[print-stub] Would print to {printer.host}:{printer.port}")


class PrinterTestView(APIView):
    permission_classes = [IsTenantAdmin]

    def post(self, request, pk):
        tenant = get_request_tenant(request)
        printer = Printer.objects.get(id=pk, tenant=tenant)
        PrinterViewSet.test_print(printer)
        log_action(
            tenant=tenant,
            user=request.user,
            action="printer.tested",
            message=f"Test print sent to '{printer.name}'",
            resource_type="printer",
            resource_id=printer.id,
            request=request,
        )
        return Response({"ok": True, "message": f"Test print queued for {printer.name}"})


class StaffViewSet(TenantScopedViewSet):
    queryset = User.objects.filter(role="STAFF")
    serializer_class = UserSerializer
    permission_classes = [IsTenantAdmin]
    audit_resource_type = "staff"

    def get_serializer_class(self):
        if self.action == "create":
            return StaffCreateSerializer
        return UserSerializer

    def get_queryset(self):
        tenant = get_request_tenant(self.request)
        if tenant is None:
            return User.objects.none()
        return User.all_objects.filter(tenant=tenant, role="STAFF")

    def partial_update(self, request, *args, **kwargs):
        user = self.get_object()
        update_fields = []
        if "is_active" in request.data or "active" in request.data:
            user.is_active = request.data.get("is_active", request.data.get("active"))
            update_fields.extend(["is_active", "updated_at"])
            log_action(
                tenant=user.tenant,
                user=request.user,
                action="staff.activated" if user.is_active else "staff.deactivated",
                message=f"Staff '{user.username}' {'activated' if user.is_active else 'deactivated'}",
                resource_type="staff",
                resource_id=user.id,
                request=request,
            )
        if "duty" in request.data:
            from apps.accounts.models import normalize_staff_duty

            user.duty = normalize_staff_duty(request.data["duty"])
            update_fields.extend(["duty", "updated_at"])
        if "name" in request.data:
            user.name = request.data["name"]
            update_fields.extend(["name", "updated_at"])
        if update_fields:
            user.save(update_fields=list(dict.fromkeys(update_fields)))
        return Response(UserSerializer(user).data)
