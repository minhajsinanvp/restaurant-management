from datetime import datetime, timezone

from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import Role, StaffDuty
from apps.accounts.permissions import IsTenantAdmin, IsTenantStaff
from apps.billing.models import RestaurantSettings
from apps.catalog.models import MenuItem
from apps.floor.models import DiningTable, TableStatus
from apps.floor.services import (
    ensure_counter_table,
    primary_table_for,
    refresh_table_occupancy,
    sync_group_status,
    tables_in_group,
)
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
        f"Time: {order.placed_at.strftime('%I:%M:%S %p')}",
        "---",
    ]
    for item in order.items.all():
        lines.append(f"{item.qty}x {item.name}  Rs.{item.unit_price * item.qty}")
        if item.note and item.note.strip():
            lines.append(f"   ** {item.note.strip()}")
    if order.note and order.note.strip():
        lines.append("---")
        lines.append(f"TABLE NOTE: {order.note.strip()}")
    lines.append("---")
    lines.append(settings.restaurant_name)
    return "\n".join(lines)


class OrderViewSet(TenantScopedViewSet):
    queryset = Order.objects.select_related("table", "staff").prefetch_related("items").all()
    serializer_class = OrderSerializer
    permission_classes = [IsTenantStaff]

    # Staff may advance serve statuses; only admin can cancel / delete / arbitrary edits
    STAFF_STATUSES = {
        OrderStatus.TAKEN,
        OrderStatus.SERVED,
        OrderStatus.SENT,  # undo take back to kitchen
        OrderStatus.READY,  # legacy pickup queue
    }

    def get_permissions(self):
        if self.action in ("destroy", "remove_item"):
            return [IsTenantAdmin()]
        return super().get_permissions()

    def create(self, request, *args, **kwargs):
        serializer = OrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        tenant = get_request_tenant(request)

        with transaction.atomic():
            raw_table_id = data.get("table_id")
            if raw_table_id:
                table = DiningTable.objects.select_related("group").get(
                    id=raw_table_id, tenant=tenant
                )
            else:
                table = ensure_counter_table(tenant)
            bill_table = primary_table_for(table)
            bill_now = bool(data.get("bill_now"))
            order = Order.objects.create(
                tenant=tenant,
                table=bill_table,
                staff=request.user if request.user.role == "STAFF" else None,
                status=OrderStatus.SERVED if bill_now else OrderStatus.SENT,
                note=data.get("note", ""),
                served_at=datetime.now(timezone.utc) if bill_now else None,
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
                    portion=item_data.get("portion") or "FULL",
                    note=item_data.get("note", ""),
                )
            if bill_now:
                sync_group_status(bill_table, TableStatus.BILLING)
            else:
                sync_group_status(bill_table, TableStatus.OCCUPIED)
            if table.id != bill_table.id:
                sync_group_status(
                    table, TableStatus.BILLING if bill_now else TableStatus.OCCUPIED
                )

            settings, _ = RestaurantSettings.objects.get_or_create(
                tenant=tenant,
                defaults={"restaurant_name": tenant.name},
            )
            if not bill_now:
                payload = _build_print_payload(order, settings)
                printer = Printer.objects.filter(tenant=tenant).first()
                PrintJob.objects.create(
                    order=order, printer=printer, payload=payload, status="QUEUED"
                )

        log_action(
            tenant=tenant,
            user=request.user,
            action="order.created",
            message=(
                f"{'Quick bill' if bill_now else 'Order'} for table {bill_table.name} "
                f"({len(data['items'])} items)"
                + (f" [group: {table.group.name}]" if table.group_id else "")
                + (" by admin" if request.user.role == Role.ADMIN else "")
            ),
            resource_type="order",
            resource_id=order.id,
            metadata={
                "table": bill_table.name,
                "item_count": len(data["items"]),
                "bill_now": bill_now,
            },
            request=request,
        )

        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        order = self.get_object()
        new_status = request.data.get("status")
        is_admin = request.user.role in (Role.ADMIN, Role.SUPERADMIN)

        if new_status in dict(OrderStatus.choices):
            if not is_admin:
                duty = getattr(request.user, "duty", StaffDuty.FLOOR) or StaffDuty.FLOOR
                if duty != StaffDuty.SERVER or new_status not in self.STAFF_STATUSES:
                    return Response(
                        {"detail": "Only server staff can set Served / Unserved."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
            now = datetime.now(timezone.utc)
            order.status = new_status
            if new_status in (OrderStatus.PAID, OrderStatus.CANCELLED):
                order.closed_at = now
                if new_status == OrderStatus.PAID and order.served_at is None:
                    order.served_at = now
            elif new_status == OrderStatus.SERVED:
                order.closed_at = None
                if order.served_at is None:
                    order.served_at = now
            elif new_status in (
                OrderStatus.OPEN,
                OrderStatus.SENT,
                OrderStatus.READY,
                OrderStatus.TAKEN,
            ):
                # Not at table yet — clear serve/close stamps
                order.closed_at = None
                order.served_at = None
                order.follow_up_at = None
            order.save(update_fields=["status", "served_at", "follow_up_at", "closed_at", "updated_at"])
            # Floor: SENT/READY/TAKEN → OCCUPIED, SERVED → BILLING
            refresh_table_occupancy(order.table)
            log_action(
                tenant=order.tenant,
                user=request.user,
                action="order.status_changed",
                message=f"Order {order.id} status → {new_status}",
                resource_type="order",
                resource_id=order.id,
                request=request,
            )
        if request.data.get("follow_up_done") is True:
            now = datetime.now(timezone.utc)
            if order.follow_up_at is None:
                order.follow_up_at = now
                order.save(update_fields=["follow_up_at", "updated_at"])
                log_action(
                    tenant=order.tenant,
                    user=request.user,
                    action="order.follow_up",
                    message=f"Guest check done for table {order.table.name}",
                    resource_type="order",
                    resource_id=order.id,
                    request=request,
                )
        if "note" in request.data:
            order.note = request.data["note"]
            order.save(update_fields=["note", "updated_at"])
        return Response(OrderSerializer(order).data)

    @action(
        detail=True,
        methods=["delete"],
        url_path=r"items/(?P<item_id>[^/.]+)",
    )
    def remove_item(self, request, pk=None, item_id=None):
        """Admin: soft-remove a line from an open order (billing edits)."""
        order = self.get_object()
        if order.status in (OrderStatus.PAID, OrderStatus.CANCELLED):
            return Response(
                {"detail": "Cannot edit items on a closed order."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        item = OrderItem.objects.filter(id=item_id, order=order).first()
        if item is None:
            return Response({"detail": "Item not found."}, status=status.HTTP_404_NOT_FOUND)

        item_name = item.name
        item_qty = item.qty
        item.delete()  # SoftDeleteModel

        remaining = order.items.count()
        if remaining == 0:
            now = datetime.now(timezone.utc)
            order.status = OrderStatus.CANCELLED
            order.closed_at = now
            order.save(update_fields=["status", "closed_at", "updated_at"])
            refresh_table_occupancy(order.table)
        else:
            refresh_table_occupancy(order.table)

        log_action(
            tenant=order.tenant,
            user=request.user,
            action="order.item_removed",
            message=f"Removed {item_qty}× {item_name} from order on {order.table.name}",
            resource_type="order",
            resource_id=order.id,
            metadata={"item_id": str(item_id), "name": item_name, "qty": item_qty},
            request=request,
        )
        return Response(OrderSerializer(order).data)
