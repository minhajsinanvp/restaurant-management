from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.accounts.permissions import IsSuperAdmin
from apps.accounts.validators import restaurant_username_taken
from apps.accounts.views import UserSerializer
from apps.orders.models import Order
from apps.tenants.logging import log_action
from apps.tenants.models import AuditLog, Tenant
from apps.tenants.services import provision_restaurant
from apps.tenants.superadmin_overview import build_restaurant_overview


class AuditLogSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.name", read_only=True, allow_null=True)
    user_username = serializers.CharField(source="user.username", read_only=True, allow_null=True)
    tenant_name = serializers.CharField(source="tenant.name", read_only=True, allow_null=True)
    tenant_slug = serializers.CharField(source="tenant.slug", read_only=True, allow_null=True)

    class Meta:
        model = AuditLog
        fields = (
            "id", "action", "message", "resource_type", "resource_id", "metadata",
            "ip_address", "created_at", "user_name", "user_username",
            "tenant_name", "tenant_slug",
        )


class RestaurantSerializer(serializers.ModelSerializer):
    admin_count = serializers.SerializerMethodField()
    staff_count = serializers.SerializerMethodField()
    order_count = serializers.SerializerMethodField()
    phone = serializers.SerializerMethodField()
    address = serializers.SerializerMethodField()
    admin_username = serializers.SerializerMethodField()

    class Meta:
        model = Tenant
        fields = (
            "id", "name", "slug", "is_active", "created_at", "updated_at",
            "admin_count", "staff_count", "order_count",
            "phone", "address", "admin_username",
        )

    def get_admin_count(self, obj):
        return obj.users.filter(role=Role.ADMIN, is_active=True).count()

    def get_staff_count(self, obj):
        return obj.users.filter(role=Role.STAFF, is_active=True).count()

    def get_order_count(self, obj):
        return Order.objects.filter(tenant=obj).count()

    def get_phone(self, obj):
        settings = getattr(obj, "settings", None)
        return settings.phone if settings and settings.phone else ""

    def get_address(self, obj):
        settings = getattr(obj, "settings", None)
        return settings.address_line if settings and settings.address_line else ""

    def get_admin_username(self, obj):
        admins = [u for u in obj.users.all() if u.role == Role.ADMIN]
        admins.sort(key=lambda u: u.created_at)
        return admins[0].username if admins else ""


class CreateRestaurantSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128)
    slug = serializers.SlugField(max_length=64)
    admin_username = serializers.CharField(max_length=64)
    admin_password = serializers.CharField(min_length=6, write_only=True)
    admin_name = serializers.CharField(max_length=128)
    admin_email = serializers.EmailField(required=False, allow_blank=True, default="")
    phone = serializers.CharField(required=False, allow_blank=True, default="")
    address = serializers.CharField(required=False, allow_blank=True, default="")
    gstin = serializers.CharField(required=False, allow_blank=True, default="")
    tax_percent = serializers.FloatField(required=False, default=5.0)
    seed_demo = serializers.BooleanField(required=False, default=False)

    def validate_admin_username(self, value):
        if restaurant_username_taken(value):
            raise serializers.ValidationError(
                "This username is already used by another restaurant account."
            )
        return value


class SuperAdminRestaurantViewSet(viewsets.ModelViewSet):
    permission_classes = [IsSuperAdmin]
    serializer_class = RestaurantSerializer
    queryset = (
        Tenant.all_objects.select_related("settings")
        .prefetch_related("users")
        .order_by("-created_at")
    )
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_serializer_class(self):
        if self.action == "create":
            return CreateRestaurantSerializer
        return RestaurantSerializer

    def create(self, request, *args, **kwargs):
        ser = CreateRestaurantSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        try:
            tenant, admin = provision_restaurant(
                name=data["name"],
                slug=data["slug"],
                admin_username=data["admin_username"],
                admin_password=data["admin_password"],
                admin_name=data["admin_name"],
                admin_email=data.get("admin_email", ""),
                phone=data.get("phone", ""),
                address=data.get("address", ""),
                gstin=data.get("gstin", ""),
                tax_percent=data.get("tax_percent", 5.0),
                seed_demo=data.get("seed_demo", False),
                created_by=request.user,
                request=request,
            )
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "restaurant": RestaurantSerializer(tenant).data,
                "admin": UserSerializer(admin).data,
            },
            status=status.HTTP_201_CREATED,
        )

    def partial_update(self, request, *args, **kwargs):
        tenant = self.get_object()
        if "is_active" in request.data or "active" in request.data:
            tenant.is_active = request.data.get("is_active", request.data.get("active"))
            tenant.save(update_fields=["is_active", "updated_at"])
            log_action(
                tenant=tenant,
                user=request.user,
                action="restaurant.suspended" if not tenant.is_active else "restaurant.activated",
                message=f"Restaurant '{tenant.name}' {'suspended' if not tenant.is_active else 'activated'}",
                resource_type="tenant",
                resource_id=tenant.id,
                request=request,
            )
        return Response(RestaurantSerializer(tenant).data)

    @action(detail=True, methods=["get", "patch"], url_path="settings")
    def restaurant_settings(self, request, pk=None):
        """Superadmin: read/update ops settings for a specific shop."""
        from apps.billing.models import RestaurantSettings
        from apps.billing.views import RestaurantSettingsSerializer

        tenant = self.get_object()
        settings, _ = RestaurantSettings.objects.get_or_create(
            tenant=tenant,
            defaults={"restaurant_name": tenant.name},
        )
        if request.method == "GET":
            return Response(
                RestaurantSettingsSerializer(
                    settings, context={"request": request, "superadmin": True}
                ).data
            )
        ser = RestaurantSettingsSerializer(
            settings,
            data=request.data,
            partial=True,
            context={"request": request, "superadmin": True},
        )
        ser.is_valid(raise_exception=True)
        ser.save()
        meta = {k: v for k, v in dict(request.data).items() if k != "manager_pin"}
        log_action(
            tenant=tenant,
            user=request.user,
            action="settings.superadmin_updated",
            message=f"Superadmin updated settings for {tenant.name}",
            resource_type="settings",
            resource_id=tenant.id,
            metadata=meta,
            request=request,
        )
        return Response(ser.data)

    @action(detail=True, methods=["get", "post"], url_path="printers")
    def printers(self, request, pk=None):
        """Superadmin: list/create LAN printers for a shop."""
        from apps.printing.models import Printer
        from apps.printing.views import PrinterSerializer
        from apps.billing.models import RestaurantSettings

        tenant = self.get_object()
        if request.method == "GET":
            settings, _ = RestaurantSettings.objects.get_or_create(
                tenant=tenant,
                defaults={"restaurant_name": tenant.name},
            )
            ser = PrinterSerializer(
                Printer.objects.filter(tenant=tenant, is_active=True).order_by("name"),
                many=True,
                context={
                    "request": request,
                    "heartbeat_seconds": settings.printer_heartbeat_seconds or 30,
                },
            )
            return Response(ser.data)

        ser = PrinterSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        printer = ser.save(tenant=tenant)
        log_action(
            tenant=tenant,
            user=request.user,
            action="printer.created",
            message=f"Printer '{printer.name}' created",
            resource_type="printer",
            resource_id=printer.id,
            request=request,
        )
        return Response(
            PrinterSerializer(
                printer,
                context={"request": request, "heartbeat_seconds": 30},
            ).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get", "post"], url_path="kitchen-stations")
    def kitchen_stations(self, request, pk=None):
        """Superadmin: list/create kitchen stations for a shop."""
        from apps.printing.models import KitchenStation, Printer
        from apps.printing.views import KitchenStationSerializer

        tenant = self.get_object()
        if request.method == "GET":
            qs = KitchenStation.objects.filter(tenant=tenant, is_active=True).select_related(
                "printer"
            ).order_by("sort_order", "name")
            return Response(
                KitchenStationSerializer(qs, many=True, context={"request": request}).data
            )

        data = dict(request.data)
        ser = KitchenStationSerializer(data=data, context={"request": request})
        # Bind printer queryset to this tenant (serializer uses request tenant otherwise)
        ser.fields["printer"] = serializers.PrimaryKeyRelatedField(
            queryset=Printer.objects.filter(tenant=tenant),
            allow_null=True,
            required=False,
        )
        ser.is_valid(raise_exception=True)
        station = ser.save(tenant=tenant)
        log_action(
            tenant=tenant,
            user=request.user,
            action="kitchen_station.created",
            message=f"Kitchen station '{station.name}' created",
            resource_type="kitchen_station",
            resource_id=station.id,
            request=request,
        )
        return Response(
            KitchenStationSerializer(station, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"], url_path="overview")
    def overview(self, request, pk=None):
        tenant = self.get_object()
        return Response(build_restaurant_overview(tenant))

    @action(detail=True, methods=["get"], url_path="logs")
    def logs(self, request, pk=None):
        tenant = self.get_object()
        qs = AuditLog.objects.filter(tenant=tenant).select_related("user", "tenant")
        action_filter = request.query_params.get("action")
        if action_filter:
            qs = qs.filter(action=action_filter)
        page = self.paginate_queryset(qs)
        ser = AuditLogSerializer(page, many=True)
        return self.get_paginated_response(ser.data)


class SuperAdminLogViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsSuperAdmin]
    serializer_class = AuditLogSerializer
    queryset = AuditLog.objects.select_related("user", "tenant").all()

    def get_queryset(self):
        qs = super().get_queryset()
        tenant_id = self.request.query_params.get("tenant_id")
        action = self.request.query_params.get("action")
        if tenant_id:
            qs = qs.filter(tenant_id=tenant_id)
        if action:
            qs = qs.filter(action=action)
        return qs
