from datetime import datetime, timezone

from django.db import transaction
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.manager_pin import require_manager_pin_or_403, set_manager_pin
from apps.accounts.models import Role
from apps.accounts.permissions import IsTenantAdmin, IsTenantStaff
from apps.billing.models import Payment, PaymentMethod, RestaurantSettings
from apps.billing.tax import compute_bill_tax
from apps.floor.models import DiningTable, TableStatus
from apps.floor.services import sync_group_status, tables_in_group
from apps.orders.models import Order, OrderStatus
from apps.printing.services import queue_bill_job
from apps.tenants.logging import actor_label, log_action
from apps.tenants.viewsets import get_request_tenant


# Shop admin may edit these ops fields
SHOP_OPS_FIELDS = (
    "discount_pin_percent",
    "void_require_pin_after_kot",
    "close_guard_unserved",
    "kot_printer",
    "bill_printer",
    "staff_bill_printer",
    "print_fallback_enabled",
    "print_fallback_to_cashier",
    "staff_can_print_bill",
    "training_mode",
)

# Technical / platform setup — superadmin only (shop can read)
SUPERADMIN_TECH_FIELDS = (
    "idle_lock_minutes",
    "invoice_prefix",
    "fy_start_month",
    "cash_rounding",
    "paper_width_mm",
    "printer_heartbeat_seconds",
    "kitchen_alert_minutes",
)

OPS_SETTINGS_FIELDS = SHOP_OPS_FIELDS + SUPERADMIN_TECH_FIELDS


class RestaurantSettingsSerializer(serializers.ModelSerializer):
    manager_pin = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        min_length=4,
        max_length=4,
        help_text="Set/replace 4-digit manager override PIN.",
    )
    manager_pin_set = serializers.SerializerMethodField()
    available_printers = serializers.SerializerMethodField()
    kot_printer_name = serializers.CharField(
        source="kot_printer.name", read_only=True, allow_null=True
    )
    bill_printer_name = serializers.CharField(
        source="bill_printer.name", read_only=True, allow_null=True
    )
    staff_bill_printer_name = serializers.CharField(
        source="staff_bill_printer.name", read_only=True, allow_null=True
    )

    class Meta:
        model = RestaurantSettings
        fields = (
            "restaurant_name",
            "phone",
            "gstin",
            "currency",
            "tax_percent",
            "tax_inclusive",
            "cgst_percent",
            "sgst_percent",
            "cgst_label",
            "sgst_label",
            "address_line",
            *OPS_SETTINGS_FIELDS,
            "kot_printer_name",
            "bill_printer_name",
            "staff_bill_printer_name",
            "available_printers",
            "manager_pin",
            "manager_pin_set",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.printing.models import Printer

        tenant = None
        if self.instance is not None:
            tenant = getattr(self.instance, "tenant", None)
        request = self.context.get("request")
        if tenant is None and request is not None:
            tenant = get_request_tenant(request)
        qs = Printer.objects.none()
        if tenant is not None:
            qs = Printer.objects.filter(tenant=tenant, is_active=True)
        self.fields["kot_printer"] = serializers.PrimaryKeyRelatedField(
            queryset=qs, allow_null=True, required=False
        )
        self.fields["bill_printer"] = serializers.PrimaryKeyRelatedField(
            queryset=qs, allow_null=True, required=False
        )
        self.fields["staff_bill_printer"] = serializers.PrimaryKeyRelatedField(
            queryset=qs, allow_null=True, required=False
        )

        # Shop PATCH cannot change platform-tech fields
        if not self.context.get("superadmin"):
            for name in SUPERADMIN_TECH_FIELDS:
                if name in self.fields:
                    self.fields[name].read_only = True

    def get_manager_pin_set(self, obj) -> bool:
        return bool(obj.manager_pin_hash)

    def get_available_printers(self, obj):
        from apps.printing.models import Printer
        from apps.printing.services import printer_is_online

        hb = obj.printer_heartbeat_seconds or 30
        rows = []
        for p in Printer.objects.filter(tenant_id=obj.tenant_id, is_active=True).order_by(
            "name"
        ):
            rows.append(
                {
                    "id": str(p.id),
                    "name": p.name,
                    "purpose": p.purpose,
                    "host": p.host or "",
                    "online": printer_is_online(p, hb) if p.last_seen_at else None,
                }
            )
        return rows

    def update(self, instance, validated_data):
        manager_pin = validated_data.pop("manager_pin", None)
        if not self.context.get("superadmin"):
            for name in SUPERADMIN_TECH_FIELDS:
                validated_data.pop(name, None)
        if "cgst_percent" in validated_data or "sgst_percent" in validated_data:
            cgst = validated_data.get("cgst_percent", instance.cgst_percent)
            sgst = validated_data.get("sgst_percent", instance.sgst_percent)
            validated_data["tax_percent"] = float(cgst or 0) + float(sgst or 0)
        elif "tax_percent" in validated_data:
            half = float(validated_data["tax_percent"] or 0) / 2
            validated_data["cgst_percent"] = half
            validated_data["sgst_percent"] = half
        instance = super().update(instance, validated_data)
        if manager_pin:
            set_manager_pin(instance, manager_pin)
            instance.refresh_from_db()
        return instance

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
    manager_pin = serializers.CharField(required=False, allow_blank=True, max_length=4)
    print_bill = serializers.BooleanField(
        required=False,
        allow_null=True,
        default=None,
        help_text="Force print on close. Null = auto (skip if staff already printed).",
    )


class PrintBillSerializer(serializers.Serializer):
    table_id = serializers.UUIDField()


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
        return Response(RestaurantSettingsSerializer(settings, context={"request": request}).data)

    def patch(self, request):
        tenant = get_request_tenant(request)
        settings, _ = RestaurantSettings.objects.get_or_create(
            tenant=tenant,
            defaults={"restaurant_name": tenant.name},
        )
        serializer = RestaurantSettingsSerializer(
            settings, data=request.data, partial=True, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        # Never log raw manager_pin
        meta = {k: v for k, v in dict(request.data).items() if k != "manager_pin"}
        log_action(
            tenant=tenant,
            user=request.user,
            action="settings.updated",
            message=f"Restaurant settings updated for {tenant.name}",
            resource_type="settings",
            resource_id=settings.tenant_id,
            metadata=meta,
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
        manager_pin = serializer.validated_data.get("manager_pin") or ""
        print_bill_opt = serializer.validated_data.get("print_bill")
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

            # Discount threshold → manager PIN (ADMIN may skip if no pin configured)
            threshold = float(settings.discount_pin_percent or 0)
            if discount > 0 and threshold > 0 and subtotal > 0:
                pct = (discount / subtotal) * 100
                if pct >= threshold:
                    is_admin = request.user.role in (Role.ADMIN, Role.SUPERADMIN)
                    if settings.manager_pin_hash:
                        denied = require_manager_pin_or_403(tenant, manager_pin)
                        if denied:
                            denied.data["discount_percent"] = round(pct, 2)
                            denied.data["threshold_percent"] = threshold
                            return denied
                    elif not is_admin:
                        return Response(
                            {
                                "detail": "Manager PIN not configured. Ask admin to set it in Settings.",
                                "code": "manager_pin_not_configured",
                            },
                            status=status.HTTP_403_FORBIDDEN,
                        )

            bill = compute_bill_tax(
                subtotal,
                discount,
                settings.tax_percent,
                bool(settings.tax_inclusive),
                cgst_percent=settings.cgst_percent,
                sgst_percent=settings.sgst_percent,
            )
            tax = bill.tax
            total = bill.due
            cgst_amt = bill.cgst
            sgst_amt = bill.sgst
            taxable_value = bill.taxable_value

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

            # Queue cashier bill unless staff already printed (unless cashier forces print).
            staff_printed = any(o.bill_printed_at for o in open_orders)
            if print_bill_opt is None:
                do_print = not staff_printed
            else:
                do_print = bool(print_bill_opt)

            if do_print:
                bill_lines: list[tuple[str, int, int]] = []
                for o in open_orders:
                    for i in o.items.all():
                        bill_lines.append((i.name, i.qty, i.unit_price * i.qty))
                job = queue_bill_job(
                    order=open_orders[0],
                    settings=settings,
                    table_name=table.name,
                    lines=bill_lines,
                    subtotal=subtotal,
                    discount=discount,
                    taxable_value=taxable_value,
                    tax=tax,
                    cgst=cgst_amt,
                    sgst=sgst_amt,
                    total=total,
                    method=method,
                    client_key=f"bill-close:{open_orders[0].id}",
                )
                if job:
                    for o in open_orders:
                        if o.bill_printed_at is None:
                            o.bill_printed_at = now
                            o.save(update_fields=["bill_printed_at", "updated_at"])

        group_label = f" ({table.group.name})" if table.group_id else ""
        disc_note = f" · discount ₹{discount}" if discount else ""
        change_note = (
            f" · cash ₹{amount_tendered} · change ₹{change_due}"
            if amount_tendered is not None and change_due is not None
            else ""
        )
        print_note = " · bill printed" if do_print else " · bill print skipped"
        log_action(
            tenant=tenant,
            user=request.user,
            action="billing.closed",
            message=(
                f"Bill closed for table {table.name}{group_label} — ₹{total} via {method}"
                f"{disc_note}{change_note}{print_note} by {actor_label(request.user)}"
            ),
            resource_type="table",
            resource_id=table_id,
            metadata={
                "total": total,
                "subtotal": subtotal,
                "discount_amount": discount,
                "tax": tax,
                "taxable_value": taxable_value,
                "cgst": cgst_amt,
                "sgst": sgst_amt,
                "tax_inclusive": bool(settings.tax_inclusive),
                "method": method,
                "amount_tendered": amount_tendered,
                "change_due": change_due,
                "group_tables": [str(t.id) for t in group_tables],
                "manager_pin_used": bool(manager_pin),
                "print_bill": do_print,
                "staff_already_printed": staff_printed,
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
                "taxable_value": taxable_value,
                "cgst": cgst_amt,
                "sgst": sgst_amt,
                "cgst_label": settings.cgst_label,
                "sgst_label": settings.sgst_label,
                "cgst_percent": settings.cgst_percent,
                "sgst_percent": settings.sgst_percent,
                "tax_inclusive": bool(settings.tax_inclusive),
                "method": method,
                "amount_tendered": amount_tendered,
                "change_due": change_due,
            }
        )


class PrintBillView(APIView):
    """Queue customer bill to cashier printer (no payment). Staff needs staff_can_print_bill."""

    permission_classes = [IsTenantStaff]

    def post(self, request):
        serializer = PrintBillSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        table_id = serializer.validated_data["table_id"]
        tenant = get_request_tenant(request)

        settings, _ = RestaurantSettings.objects.get_or_create(
            tenant=tenant, defaults={"restaurant_name": tenant.name}
        )

        is_admin = request.user.role in (Role.ADMIN, Role.SUPERADMIN)
        if not is_admin and not settings.staff_can_print_bill:
            return Response(
                {"detail": "Staff bill print is disabled for this restaurant."},
                status=status.HTTP_403_FORBIDDEN,
            )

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
        bill = compute_bill_tax(
            subtotal,
            0,
            settings.tax_percent,
            bool(settings.tax_inclusive),
            cgst_percent=settings.cgst_percent,
            sgst_percent=settings.sgst_percent,
        )

        bill_lines: list[tuple[str, int, int]] = []
        for o in open_orders:
            for i in o.items.all():
                bill_lines.append((i.name, i.qty, i.unit_price * i.qty))

        from uuid import uuid4

        now = datetime.now(timezone.utc)
        job = queue_bill_job(
            order=open_orders[0],
            settings=settings,
            table_name=table.name,
            lines=bill_lines,
            subtotal=subtotal,
            discount=0,
            taxable_value=bill.taxable_value,
            tax=bill.tax,
            cgst=bill.cgst,
            sgst=bill.sgst,
            total=bill.due,
            method="DUE",
            client_key=f"bill-print:{open_orders[0].id}:{uuid4().hex[:12]}",
            for_staff=not is_admin,
        )

        printer = job.printer if job else None
        if job and printer:
            for o in open_orders:
                o.bill_printed_at = now
                o.save(update_fields=["bill_printed_at", "updated_at"])

        log_action(
            tenant=tenant,
            user=request.user,
            action="billing.staff_print" if not is_admin else "billing.print",
            message=(
                f"{'Staff' if not is_admin else 'Cashier'} bill print for table {table.name} "
                f"— ₹{bill.due} by {actor_label(request.user)}"
                + (f" → {printer.name}" if printer else "")
            ),
            resource_type="order",
            resource_id=open_orders[0].id,
            metadata={
                "table_id": str(table_id),
                "table": table.name,
                "total": bill.due,
                "printer_id": str(printer.id) if printer else None,
                "printer_name": printer.name if printer else None,
                "for_staff": not is_admin,
            },
            request=request,
        )

        if job is None:
            return Response(
                {"detail": "Bill not printed (training mode or no printer)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if printer is None:
            return Response(
                {
                    "detail": "No bill printer configured. Ask admin to set cashier printer.",
                    "total": bill.due,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "ok": True,
                "table_id": str(table_id),
                "total": bill.due,
                "subtotal": subtotal,
                "tax": bill.tax,
                "print_job_id": str(job.id),
                "printer_name": printer.name,
                "bill_printed_at": now.isoformat(),
            }
        )
