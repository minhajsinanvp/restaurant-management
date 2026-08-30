from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsTenantAdmin
from apps.accounts.views import StaffCreateSerializer, UserSerializer
from apps.printing.models import Printer
from apps.tenants.viewsets import TenantScopedViewSet


class PrinterSerializer(serializers.ModelSerializer):
    class Meta:
        model = Printer
        fields = ("id", "name", "host", "port", "active", "created_at", "updated_at")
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
        printer = Printer.objects.get(id=pk, tenant=get_request_tenant(request))
        PrinterViewSet.test_print(printer)
        return Response({"ok": True, "message": f"Test print queued for {printer.name}"})


class StaffViewSet(TenantScopedViewSet):
    queryset = User.objects.filter(role="STAFF")
    serializer_class = UserSerializer
    permission_classes = [IsTenantAdmin]

    def get_serializer_class(self):
        if self.action == "create":
            return StaffCreateSerializer
        return UserSerializer

    def get_queryset(self):
        return super().get_queryset().filter(role="STAFF")

    def partial_update(self, request, *args, **kwargs):
        user = self.get_object()
        if "active" in request.data:
            user.active = request.data["active"]
            user.save(update_fields=["active", "updated_at"])
        return Response(UserSerializer(user).data)
