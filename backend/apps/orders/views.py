from datetime import datetime, timezone

from django.db import transaction
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.manager_pin import require_manager_pin_or_403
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
)
from apps.orders.models import Order, OrderItem, OrderStatus
from apps.orders.serializers import OrderCreateSerializer, OrderSerializer
from apps.printing.models import PrintJob
from apps.printing.services import queue_kot_jobs
from apps.tenants.logging import actor_label, log_action
from apps.tenants.viewsets import TenantScopedViewSet, get_request_tenant


class OrderViewSet(TenantScopedViewSet):
    queryset = (
        Order.objects.select_related("table", "staff", "payment")
        .prefetch_related("items")
        .all()
    )
    serializer_class = OrderSerializer
    permission_classes = [IsTenantStaff]

    STAFF_STATUSES = {
        OrderStatus.TAKEN,
        OrderStatus.SERVED,
        OrderStatus.SENT,
        OrderStatus.READY,
    }

    def get_queryset(self):
        qs = super().get_queryset()
        status_param = (self.request.query_params.get("status") or "").strip().upper()
        if status_param == "OPEN":
            qs = qs.exclude(status__in=[OrderStatus.PAID, OrderStatus.CANCELLED])
        elif status_param:
            qs = qs.filter(status=status_param)
        return qs

    def get_permissions(self):
        if self.action in ("destroy",):
            return [IsTenantAdmin()]
        return super().get_permissions()

    def create(self, request, *args, **kwargs):
        serializer = OrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        tenant = get_request_tenant(request)
        if tenant is None:
            return Response(
                {"detail": "No restaurant on this account."},
                status=status.HTTP_403_FORBIDDEN,
            )
        client_key = (data.get("client_key") or "").strip()

        if client_key:
            existing_job = (
                PrintJob.objects.filter(
                    client_key__startswith=f"{client_key}:",
                    order__tenant=tenant,
                    is_active=True,
                )
                .select_related("order")
                .first()
            )
            if existing_job:
                return Response(
                    OrderSerializer(existing_job.order).data,
                    status=status.HTTP_200_OK,
                )
            existing_job = (
                PrintJob.objects.filter(
                    client_key=client_key, order__tenant=tenant, is_active=True
                )
                .select_related("order")
                .first()
            )
            if existing_job:
                return Response(
                    OrderSerializer(existing_job.order).data,
                    status=status.HTTP_200_OK,
                )

        with transaction.atomic():
            raw_table_id = data.get("table_id")
            if raw_table_id:
                table = (
                    DiningTable.objects.select_related("group")
                    .filter(id=raw_table_id, tenant=tenant)
                    .first()
                )
                if table is None:
                    return Response(
                        {"detail": "Table not found."},
                        status=status.HTTP_400_BAD_REQUEST,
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
                Order.objects.filter(
                    tenant=tenant,
                    table_id=bill_table.id,
                    status__in=[
                        OrderStatus.OPEN,
                        OrderStatus.SENT,
                        OrderStatus.READY,
                        OrderStatus.TAKEN,
                        OrderStatus.SERVED,
                    ],
                ).exclude(pk=order.pk).update(bill_printed_at=None)
                queue_kot_jobs(
                    order,
                    settings,
                    client_key=client_key,
                    training_mode=bool(settings.training_mode),
                )

        log_action(
            tenant=tenant,
            user=request.user,
            action="order.created",
            message=(
                f"{'Quick bill' if bill_now else 'Order'} for table {bill_table.name} "
                f"({len(data['items'])} items) by {actor_label(request.user)}"
                + (f" [group: {table.group.name}]" if table.group_id else "")
                + (" [training]" if settings.training_mode else "")
            ),
            resource_type="order",
            resource_id=order.id,
            metadata={
                "table": bill_table.name,
                "item_count": len(data["items"]),
                "bill_now": bill_now,
                "client_key": client_key or None,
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
                order.closed_at = None
                order.served_at = None
                order.follow_up_at = None
            order.save(
                update_fields=["status", "served_at", "follow_up_at", "closed_at", "updated_at"]
            )
            refresh_table_occupancy(order.table)
            log_action(
                tenant=order.tenant,
                user=request.user,
                action="order.status_changed",
                message=(
                    f"Table {order.table.name}: order → {new_status} "
                    f"by {actor_label(request.user)}"
                ),
                resource_type="order",
                resource_id=order.id,
                metadata={"status": new_status, "table": order.table.name},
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
                    message=(
                        f"Guest check done for table {order.table.name} "
                        f"by {actor_label(request.user)}"
                    ),
                    resource_type="order",
                    resource_id=order.id,
                    metadata={"table": order.table.name},
                    request=request,
                )
        if "note" in request.data:
            order.note = request.data["note"]
            order.save(update_fields=["note", "updated_at"])
        return Response(OrderSerializer(order).data)

    @action(
        detail=True,
        methods=["delete", "post"],
        url_path=r"items/(?P<item_id>[^/.]+)",
    )
    def remove_item(self, request, pk=None, item_id=None):
        """Remove line. After KOT: manager PIN + reason (unless ADMIN). POST preferred for body."""
        return self._void_or_remove_item(request, item_id)

    def _void_or_remove_item(self, request, item_id):
        order = self.get_object()
        if order.status in (OrderStatus.PAID, OrderStatus.CANCELLED):
            return Response(
                {"detail": "Cannot edit items on a closed order."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        item = OrderItem.objects.filter(id=item_id, order=order).first()
        if item is None:
            return Response({"detail": "Item not found."}, status=status.HTTP_404_NOT_FOUND)

        settings, _ = RestaurantSettings.objects.get_or_create(
            tenant=order.tenant,
            defaults={"restaurant_name": order.tenant.name},
        )
        kot_printed = order.status in (
            OrderStatus.SENT,
            OrderStatus.READY,
            OrderStatus.TAKEN,
            OrderStatus.SERVED,
        ) or PrintJob.objects.filter(order=order, is_active=True).exists()

        data = request.data if hasattr(request, "data") else {}
        reason = (data.get("reason") or request.query_params.get("reason") or "").strip()
        manager_pin = (
            data.get("manager_pin")
            or request.query_params.get("manager_pin")
            or ""
        )

        is_admin = request.user.role in (Role.ADMIN, Role.SUPERADMIN)
        if kot_printed and settings.void_require_pin_after_kot and not is_admin:
            denied = require_manager_pin_or_403(order.tenant, manager_pin)
            if denied:
                return denied
            if not reason:
                return Response(
                    {
                        "detail": "Reason required when voiding after KOT.",
                        "code": "void_reason_required",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
        elif kot_printed and is_admin and not reason:
            reason = "admin_void"

        item_name = item.name
        item_qty = item.qty
        item.delete()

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
            action="order.item_voided" if kot_printed else "order.item_removed",
            message=(
                f"Removed {item_qty}× {item_name} from order on {order.table.name} "
                f"by {actor_label(request.user)}"
                + (f" — {reason}" if reason else "")
            ),
            resource_type="order",
            resource_id=order.id,
            metadata={
                "item_id": str(item_id),
                "name": item_name,
                "qty": item_qty,
                "reason": reason or None,
                "after_kot": kot_printed,
            },
            request=request,
        )
        return Response(OrderSerializer(order).data)
