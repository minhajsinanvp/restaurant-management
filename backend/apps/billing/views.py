from datetime import datetime, timezone

from django.db import transaction
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsTenantAdmin, IsTenantStaff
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
            "restaurant_name",
            "phone",
            "gstin",
            "currency",
            "tax_percent",
            "kitchen_alert_minutes",
            "address_line",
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
    discount_amount = serializers.IntegerField(
        required=False,
        default=0,
        min_value=0,
        help_text="Optional ₹ discount off subtotal before tax.",
    )


class SettingsView(APIView):
    def get_permissions(self):
        if self.request.method == "GET":
            return [IsTenantStaff()]
        return [IsTenantAdmin()]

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


def _order_subtotal(order: Order) -> int:
    return sum(i.unit_price * i.qty for i in order.items.all())


def _distribute_amounts(order_subtotals: list[int], grand_total: int) -> list[int]:
    """Split grand_total across orders proportional to subtotals; remainder on last."""
    n = len(order_subtotals)
    if n == 0:
        return []
    s = sum(order_subtotals)
    if s <= 0 or grand_total <= 0:
        return [0] * n
    amounts = []
    allocated = 0
    for i, sub in enumerate(order_subtotals):
        if i == n - 1:
            amounts.append(grand_total - allocated)
        else:
            part = round(grand_total * sub / s)
            amounts.append(part)
            allocated += part
    return amounts


class CloseBillingView(APIView):
    permission_classes = [IsTenantAdmin]

    def post(self, request):
        serializer = CloseBillingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        table_id = serializer.validated_data["table_id"]
        method = serializer.validated_data["method"]
        amount_tendered = serializer.validated_data.get("amount_tendered")
        discount_req = serializer.validated_data.get("discount_amount") or 0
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

            if not open_orders:
                return Response(
                    {"detail": "No open orders on this table."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            order_subs = [_order_subtotal(o) for o in open_orders]
            subtotal = sum(order_subs)
            discount = min(max(0, discount_req), subtotal)
            taxable = subtotal - discount
            tax = round(taxable * settings.tax_percent / 100) if taxable > 0 else 0
            total = taxable + tax

            payment_amounts = _distribute_amounts(order_subs, total)

            change_due = None
            if amount_tendered is not None:
                if amount_tendered < total:
                    return Response(
                        {
                            "detail": f"Cash given (₹{amount_tendered}) is less than bill (₹{total}).",
                            "total": total,
                            "subtotal": subtotal,
                            "discount_amount": discount,
                            "tax": tax,
                            "amount_tendered": amount_tendered,
                            "shortfall": total - amount_tendered,
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                change_due = amount_tendered - total

            now = datetime.now(timezone.utc)
            for order, amount in zip(open_orders, payment_amounts):
                Payment.objects.update_or_create(
                    order=order,
                    defaults={
                        "method": method,
                        "amount": amount,
                        "amount_tendered": amount_tendered,
                        "change_due": change_due,
                        "discount_amount": discount if discount else None,
                    },
                )
                order.status = OrderStatus.PAID
                order.closed_at = now
                if order.served_at is None:
                    order.served_at = now
                order.save(update_fields=["status", "served_at", "closed_at", "updated_at"])

            sync_group_status(table, TableStatus.FREE)

        group_label = f" ({table.group.name})" if table.group_id else ""
        disc_note = f" · discount ₹{discount}" if discount else ""
        change_note = (
            f" · cash ₹{amount_tendered} · change ₹{change_due}"
            if amount_tendered is not None and change_due is not None
            else ""
        )
        log_action(
            tenant=tenant,
            user=request.user,
            action="billing.closed",
            message=(
                f"Bill closed for table {table.name}{group_label} — ₹{total} via {method}"
                f"{disc_note}{change_note}"
            ),
            resource_type="table",
            resource_id=table_id,
            metadata={
                "total": total,
                "subtotal": subtotal,
                "discount_amount": discount,
                "tax": tax,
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
                "subtotal": subtotal,
                "discount_amount": discount,
                "tax": tax,
                "method": method,
                "amount_tendered": amount_tendered,
                "change_due": change_due,
            }
        )
