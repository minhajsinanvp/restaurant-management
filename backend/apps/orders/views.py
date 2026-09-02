from datetime import datetime, timezone

from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.accounts.permissions import IsTenantAdmin, IsTenantStaff
from apps.billing.models import RestaurantSettings
from apps.catalog.models import MenuItem
from apps.floor.models import DiningTable, TableStatus
from apps.orders.models import Order, OrderItem, OrderStatus
from apps.orders.serializers import OrderCreateSerializer, OrderSerializer
from apps.printing.models import PrintJob, Printer
from apps.tenants.logging import log_action
from apps.tenants.viewsets import get_request_tenant, TenantScopedViewSet


def _build_print_payload(order: Order, settings: RestaurantSettings) -> str:
    lines = [
        f"=== {settings.restaurant_name} ===",
        f"Table: {order.table.name}",
        f"Order: {order.id}",
        f"Time: {order.placed_at.strftime('%H:%M')}",
        "---",
    ]
    for item in order.items.all():
        lines.append(f"{item.qty}x {item.name}  Rs.{item.unit_price * item.qty}")
        if item.note:
            lines.append(f"   Note: {item.note}")
    lines.append("---")
    lines.append(settings.restaurant_name)
    return "\n".join(lines)


class OrderViewSet(TenantScopedViewSet):
    queryset = Order.objects.select_related("table", "staff").prefetch_related("items").all()
    serializer_class = OrderSerializer
    permission_classes = [IsTenantStaff]

    def get_permissions(self):
        if self.action in ("partial_update", "update", "destroy"):
            return [IsTenantAdmin()]
        return super().get_permissions()

    def create(self, request, *args, **kwargs):
        serializer = OrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        tenant = get_request_tenant(request)

        with transaction.atomic():
            table = DiningTable.objects.get(id=data["table_id"], tenant=tenant)
            order = Order.objects.create(
                tenant=tenant,
                table=table,
                staff=request.user if request.user.role == "STAFF" else None,
                status=OrderStatus.SENT,
                note=data.get("note", ""),
            )
            for item_data in data["items"]:
                menu_item = None
                if item_data.get("menu_item_id"):
                    menu_item = MenuItem.objects.filter(
                        id=item_data["menu_item_id"], tenant=tenant
                    ).first()
                OrderItem.objects.create(
                    order=order,
                    menu_item=menu_item,
                    name=item_data["name"],
                    unit_price=item_data["unit_price"],
                    qty=item_data["qty"],
                    note=item_data.get("note", ""),
                )
            table.status = TableStatus.OCCUPIED
            table.save(update_fields=["status"])

            settings, _ = RestaurantSettings.objects.get_or_create(
                tenant=tenant,
                defaults={"restaurant_name": tenant.name},
            )
            payload = _build_print_payload(order, settings)
            printer = Printer.objects.filter(tenant=tenant, active=True).first()
            PrintJob.objects.create(order=order, printer=printer, payload=payload, status="QUEUED")

        log_action(
            tenant=tenant,
            user=request.user,
            action="order.created",
            message=(
                f"Order placed for table {table.name} ({len(data['items'])} items)"
                + (" by admin" if request.user.role == Role.ADMIN else "")
            ),
            resource_type="order",
            resource_id=order.id,
            metadata={"table": table.name, "item_count": len(data["items"])},
            request=request,
        )

        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        order = self.get_object()
        new_status = request.data.get("status")
        if new_status in dict(OrderStatus.choices):
            order.status = new_status
            if new_status == OrderStatus.SERVED:
                order.closed_at = datetime.now(timezone.utc)
            order.save(update_fields=["status", "closed_at", "updated_at"])
            log_action(
                tenant=order.tenant,
                user=request.user,
                action="order.status_changed",
                message=f"Order {order.id} status → {new_status}",
                resource_type="order",
                resource_id=order.id,
                request=request,
            )
        if "note" in request.data:
            order.note = request.data["note"]
            order.save(update_fields=["note", "updated_at"])
        return Response(OrderSerializer(order).data)
