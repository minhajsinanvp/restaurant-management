from datetime import datetime, timezone

from django.db import transaction
from django.db.models import Sum
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsTenantAdmin
from apps.billing.models import Payment, PaymentMethod, RestaurantSettings
from apps.floor.models import DiningTable, TableStatus
from apps.orders.models import Order, OrderStatus
from apps.tenants.logging import log_action
from apps.tenants.viewsets import get_request_tenant


class RestaurantSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = RestaurantSettings
        fields = (
            "restaurant_name", "phone", "gstin", "currency", "tax_percent", "address_line",
        )


class CloseBillingSerializer(serializers.Serializer):
    table_id = serializers.UUIDField()
    method = serializers.ChoiceField(choices=PaymentMethod.choices, default=PaymentMethod.CASH)


class SettingsView(APIView):
    permission_classes = [IsTenantAdmin]

    def get(self, request):
        tenant = get_request_tenant(request)
        settings, _ = RestaurantSettings.objects.get_or_create(
            tenant=tenant,
            defaults={"restaurant_name": tenant.name},
        )
        return Response(RestaurantSettingsSerializer(settings).data)

    def patch(self, request):
        tenant = get_request_tenant(request)
        settings, _ = RestaurantSettings.objects.get_or_create(
            tenant=tenant,
            defaults={"restaurant_name": tenant.name},
        )
        serializer = RestaurantSettingsSerializer(settings, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        log_action(
            tenant=tenant,
            user=request.user,
            action="settings.updated",
            message=f"Restaurant settings updated for {tenant.name}",
            resource_type="settings",
            resource_id=settings.tenant_id,
            metadata=request.data,
            request=request,
        )
        return Response(serializer.data)


class CloseBillingView(APIView):
    permission_classes = [IsTenantAdmin]

    def post(self, request):
        serializer = CloseBillingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        table_id = serializer.validated_data["table_id"]
        method = serializer.validated_data["method"]
        tenant = get_request_tenant(request)

        settings, _ = RestaurantSettings.objects.get_or_create(
            tenant=tenant, defaults={"restaurant_name": tenant.name}
        )

        with transaction.atomic():
            table = DiningTable.objects.get(id=table_id, tenant=tenant)
            open_orders = Order.objects.filter(
                tenant=tenant,
                table=table,
                status__in=[OrderStatus.OPEN, OrderStatus.SENT, OrderStatus.READY, OrderStatus.SERVED],
            ).prefetch_related("items")

            total = 0
            for order in open_orders:
                subtotal = sum(i.unit_price * i.qty for i in order.items.all())
                tax = round(subtotal * settings.tax_percent / 100)
                amount = subtotal + tax
                total += amount
                Payment.objects.update_or_create(
                    order=order,
                    defaults={"method": method, "amount": amount},
                )
                order.status = OrderStatus.PAID
                order.closed_at = datetime.now(timezone.utc)
                order.save(update_fields=["status", "closed_at", "updated_at"])

            table.status = TableStatus.FREE
            table.save(update_fields=["status", "updated_at"])

        log_action(
            tenant=tenant,
            user=request.user,
            action="billing.closed",
            message=f"Bill closed for table {table.name} — ₹{total} via {method}",
            resource_type="table",
            resource_id=table_id,
            metadata={"total": total, "method": method},
            request=request,
        )

        return Response({"table_id": str(table_id), "total": total, "method": method})
