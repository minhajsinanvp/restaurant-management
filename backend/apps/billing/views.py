from datetime import datetime, timezone

from django.db import transaction
from django.db.models import Sum
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsTenantAdmin
from apps.billing.models import Payment, PaymentMethod, RestaurantSettings
from apps.floor.models import DiningTable, TableStatus
from apps.floor.services import sync_group_status, tables_in_group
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
    amount_tendered = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=0,
        help_text="Optional cash given by guest. Used to compute change.",
    )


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
        amount_tendered = serializer.validated_data.get("amount_tendered")
        tenant = get_request_tenant(request)

        settings, _ = RestaurantSettings.objects.get_or_create(
            tenant=tenant, defaults={"restaurant_name": tenant.name}
        )

        with transaction.atomic():
            table = DiningTable.objects.select_related("group").get(id=table_id, tenant=tenant)
            group_tables = tables_in_group(table)
            group_table_ids = [t.id for t in group_tables]
            open_orders = list(
                Order.objects.filter(
                    tenant=tenant,
                    table_id__in=group_table_ids,
                    status__in=[
                        OrderStatus.OPEN,
                        OrderStatus.SENT,
                        OrderStatus.READY,
                        OrderStatus.TAKEN,
                        OrderStatus.SERVED,
                    ],
                ).prefetch_related("items")
            )

            order_amounts: list[tuple[Order, int]] = []
            total = 0
            for order in open_orders:
                subtotal = sum(i.unit_price * i.qty for i in order.items.all())
                tax = round(subtotal * settings.tax_percent / 100)
                amount = subtotal + tax
                order_amounts.append((order, amount))
                total += amount

            change_due = None
            if amount_tendered is not None:
                if amount_tendered < total:
                    return Response(
                        {
                            "detail": f"Cash given (₹{amount_tendered}) is less than bill (₹{total}).",
                            "total": total,
                            "amount_tendered": amount_tendered,
                            "shortfall": total - amount_tendered,
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                change_due = amount_tendered - total

            now = datetime.now(timezone.utc)
            for order, amount in order_amounts:
                Payment.objects.update_or_create(
                    order=order,
                    defaults={
                        "method": method,
                        "amount": amount,
                        "amount_tendered": amount_tendered,
                        "change_due": change_due,
                    },
                )
                order.status = OrderStatus.PAID
                order.closed_at = now
                if order.served_at is None:
                    order.served_at = now
                order.save(update_fields=["status", "served_at", "closed_at", "updated_at"])

            sync_group_status(table, TableStatus.FREE)

        group_label = f" ({table.group.name})" if table.group_id else ""
        change_note = (
            f" · cash ₹{amount_tendered} · change ₹{change_due}"
            if amount_tendered is not None and change_due is not None
            else ""
        )
        log_action(
            tenant=tenant,
            user=request.user,
            action="billing.closed",
            message=f"Bill closed for table {table.name}{group_label} — ₹{total} via {method}{change_note}",
            resource_type="table",
            resource_id=table_id,
            metadata={
                "total": total,
                "method": method,
                "amount_tendered": amount_tendered,
                "change_due": change_due,
                "group_tables": [str(t.id) for t in group_tables],
            },
            request=request,
        )

        return Response(
            {
                "table_id": str(table_id),
                "total": total,
                "method": method,
                "amount_tendered": amount_tendered,
                "change_due": change_due,
            }
        )
