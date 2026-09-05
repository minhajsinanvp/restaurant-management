from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsSuperAdmin, IsTenantAdmin, IsTenantStaff
from apps.accounts.views import StaffCreateSerializer, UserSerializer
from apps.billing.models import RestaurantSettings
from apps.printing.models import KitchenStation, PrintJob, PrintJobStatus, Printer
from apps.printing.services import printer_is_online
from apps.tenants.logging import log_action
from apps.tenants.viewsets import TenantScopedViewSet, get_request_tenant


class PrinterSerializer(serializers.ModelSerializer):
    online = serializers.SerializerMethodField()

    class Meta:
        model = Printer
        fields = (
            "id",
            "name",
            "host",
            "port",
            "connection",
            "purpose",
            "is_active",
            "last_seen_at",
            "last_error",
            "online",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "last_seen_at", "last_error", "online", "created_at", "updated_at")

    def get_online(self, obj):
        hb = self.context.get("heartbeat_seconds", 30)
        return printer_is_online(obj, hb)


class KitchenStationSerializer(serializers.ModelSerializer):
    printer_id = serializers.UUIDField(source="printer.id", read_only=True, allow_null=True)
    printer_name = serializers.CharField(source="printer.name", read_only=True, allow_null=True)

    class Meta:
        model = KitchenStation
        fields = (
            "id",
            "name",
            "sort_order",
            "printer",
            "printer_id",
            "printer_name",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "printer_id", "printer_name", "created_at", "updated_at")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tenant = get_request_tenant(self.context.get("request"))
        if tenant is not None:
            self.fields["printer"] = serializers.PrimaryKeyRelatedField(
                queryset=Printer.objects.filter(tenant=tenant),
                allow_null=True,
                required=False,
            )


class PrintJobSerializer(serializers.ModelSerializer):
    printer_name = serializers.CharField(source="printer.name", read_only=True, allow_null=True)
    printer_host = serializers.CharField(source="printer.host", read_only=True, allow_null=True)
    printer_port = serializers.IntegerField(source="printer.port", read_only=True, allow_null=True)
    station_name = serializers.CharField(source="station.name", read_only=True, allow_null=True)
    table_name = serializers.CharField(source="order.table.name", read_only=True, allow_null=True)

    class Meta:
        model = PrintJob
        fields = (
            "id",
            "order",
            "printer",
            "printer_name",
            "printer_host",
            "printer_port",
            "station",
            "station_name",
            "table_name",
            "kind",
            "payload",
            "status",
            "attempts",
            "last_error",
            "client_key",
            "printed_at",
            "created_at",
        )
        read_only_fields = fields


class PrinterViewSet(TenantScopedViewSet):
    queryset = Printer.objects.all()
    serializer_class = PrinterSerializer
    permission_classes = [IsTenantAdmin]

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        tenant = get_request_tenant(self.request)
        hb = 30
        if tenant:
            settings, _ = RestaurantSettings.objects.get_or_create(
                tenant=tenant, defaults={"restaurant_name": tenant.name}
            )
            hb = settings.printer_heartbeat_seconds or 30
        ctx["heartbeat_seconds"] = hb
        return ctx

    def get_permissions(self):
        if self.action in ("list", "retrieve", "heartbeat", "claim_jobs"):
            return [IsTenantStaff()]
        return [IsSuperAdmin()]

    @staticmethod
    def test_print(printer: Printer):
        print(f"[print-stub] Would print to {printer.host}:{printer.port}")

    @action(detail=True, methods=["post"], url_path="heartbeat")
    def heartbeat(self, request, pk=None):
        printer = self.get_object()
        error = (request.data.get("error") or "")[:255]
        printer.mark_seen(error=error)
        return Response({"ok": True, "last_seen_at": printer.last_seen_at})

    @action(detail=True, methods=["get"], url_path="jobs")
    def claim_jobs(self, request, pk=None):
        """Print agent: list QUEUED jobs for this printer (oldest first)."""
        printer = self.get_object()
        jobs = PrintJob.objects.filter(
            printer=printer,
            status=PrintJobStatus.QUEUED,
            is_active=True,
        ).select_related("order", "order__table", "station")[:50]
        return Response(PrintJobSerializer(jobs, many=True).data)


class KitchenStationViewSet(TenantScopedViewSet):
    queryset = KitchenStation.objects.select_related("printer").all()
    serializer_class = KitchenStationSerializer
    permission_classes = [IsTenantAdmin]
    audit_resource_type = "kitchen_station"

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [IsTenantAdmin()]
        return [IsSuperAdmin()]


class PrintJobViewSet(TenantScopedViewSet):
    queryset = PrintJob.objects.select_related(
        "printer", "station", "order", "order__table"
    ).all()
    serializer_class = PrintJobSerializer
    permission_classes = [IsTenantStaff]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        tenant = get_request_tenant(self.request)
        if tenant is None:
            return PrintJob.objects.none()
        qs = PrintJob.objects.filter(order__tenant=tenant).select_related(
            "printer", "station", "order", "order__table"
        )
        status_filter = self.request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter.upper())
        kind = self.request.query_params.get("kind")
        if kind:
            qs = qs.filter(kind=kind.upper())
        purpose = self.request.query_params.get("purpose")
        if purpose:
            qs = qs.filter(printer__purpose=purpose.upper())
        return qs

    @action(detail=True, methods=["post"], url_path="ack")
    def ack(self, request, pk=None):
        job = self.get_object()
        new_status = (request.data.get("status") or "").upper()
        if new_status not in dict(PrintJobStatus.choices):
            return Response({"detail": "Invalid status"}, status=status.HTTP_400_BAD_REQUEST)
        job.status = new_status
        job.attempts = int(job.attempts or 0) + 1
        job.last_error = (request.data.get("error") or "")[:255]
        update = ["status", "attempts", "last_error"]
        if new_status == PrintJobStatus.DONE:
            job.printed_at = timezone.now()
            update.append("printed_at")
        job.save(update_fields=update)
        if job.printer_id:
            if new_status == PrintJobStatus.DONE:
                job.printer.mark_seen()
            elif new_status == PrintJobStatus.FAILED:
                job.printer.mark_seen(error=job.last_error)
        return Response(PrintJobSerializer(job).data)


class PrinterTestView(APIView):
    permission_classes = [IsTenantAdmin]

    def post(self, request, pk):
        tenant = get_request_tenant(request)
        printer = Printer.objects.get(id=pk, tenant=tenant)
        PrinterViewSet.test_print(printer)
        printer.mark_seen()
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
            if not user.is_active:
                user.token_version = int(getattr(user, "token_version", 0) or 0) + 1
                update_fields.append("token_version")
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
