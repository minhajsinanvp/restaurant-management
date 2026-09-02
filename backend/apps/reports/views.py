from datetime import datetime, timezone

from django.db.models import Avg, Count, Sum
from django.db.models.functions import ExtractHour
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsTenantAdmin
from apps.billing.models import Payment
from apps.floor.models import DiningTable, TableStatus
from apps.orders.models import Order, OrderStatus
from apps.tenants.viewsets import get_request_tenant

STATUS_LABELS = {
    OrderStatus.OPEN: "New orders",
    OrderStatus.SENT: "In kitchen",
    OrderStatus.READY: "At pass",
    OrderStatus.TAKEN: "Taken — to table",
    OrderStatus.SERVED: "Waiting for bill",
    OrderStatus.PAID: "Paid today",
    OrderStatus.CANCELLED: "Cancelled",
}

PAYMENT_LABELS = {
    "CASH": "Cash",
    "UPI": "UPI",
    "CARD": "Card",
    "OTHER": "Other",
}


def _hour_label(hour: int) -> str:
    if hour == 0:
        return "12 AM"
    if hour < 12:
        return f"{hour} AM"
    if hour == 12:
        return "12 PM"
    return f"{hour - 12} PM"


class TodayReportView(APIView):
    permission_classes = [IsTenantAdmin]

    def get(self, request):
        tenant = get_request_tenant(request)
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

        paid_orders = Order.objects.filter(
            tenant=tenant,
            status=OrderStatus.PAID,
            closed_at__gte=today_start,
        )
        payments = Payment.objects.filter(order__in=paid_orders)
        revenue = payments.aggregate(total=Sum("amount"))["total"] or 0
        order_count = paid_orders.count()
        avg_ticket = payments.aggregate(avg=Avg("amount"))["avg"] or 0

        by_method = (
            payments.values("method")
            .annotate(count=Count("id"), total=Sum("amount"))
            .order_by("-total")
        )
        payments_by_method = [
            {
                "method": row["method"],
                "label": PAYMENT_LABELS.get(row["method"], row["method"]),
                "count": row["count"],
                "total": row["total"] or 0,
            }
            for row in by_method
        ]

        open_tables = Order.objects.filter(
            tenant=tenant,
            status__in=[
                OrderStatus.OPEN,
                OrderStatus.SENT,
                OrderStatus.READY,
                OrderStatus.TAKEN,
                OrderStatus.SERVED,
            ],
        ).values("table_id").distinct().count()

        print_jobs = Order.objects.filter(
            tenant=tenant,
            placed_at__gte=today_start,
        ).count()

        today_orders = Order.objects.filter(tenant=tenant, placed_at__gte=today_start)
        orders_by_status = []
        for status, label in STATUS_LABELS.items():
            count = today_orders.filter(status=status).count()
            if count > 0 or status in (
                OrderStatus.OPEN,
                OrderStatus.SENT,
                OrderStatus.READY,
                OrderStatus.TAKEN,
                OrderStatus.SERVED,
            ):
                orders_by_status.append({"status": status, "label": label, "count": count})

        active_pipeline = sum(
            row["count"]
            for row in orders_by_status
            if row["status"] in (
                OrderStatus.OPEN,
                OrderStatus.SENT,
                OrderStatus.READY,
                OrderStatus.TAKEN,
                OrderStatus.SERVED,
            )
        )

        hourly_rows = (
            payments.filter(paid_at__gte=today_start)
            .annotate(hour=ExtractHour("paid_at"))
            .values("hour")
            .annotate(revenue=Sum("amount"), orders=Count("id"))
            .order_by("hour")
        )
        hourly_sales = [
            {
                "hour": row["hour"],
                "label": _hour_label(row["hour"]),
                "revenue": row["revenue"] or 0,
                "orders": row["orders"],
            }
            for row in hourly_rows
        ]

        tables = DiningTable.objects.filter(tenant=tenant)
        table_total = tables.count()
        table_free = tables.filter(status=TableStatus.FREE).count()
        table_busy = tables.filter(status=TableStatus.OCCUPIED).count()
        table_billing = tables.filter(status=TableStatus.BILLING).count()

        return Response({
            "revenue": revenue,
            "order_count": order_count,
            "avg_ticket": round(avg_ticket),
            "open_tables": open_tables,
            "print_jobs": print_jobs,
            "payments_by_method": payments_by_method,
            "orders_by_status": orders_by_status,
            "active_pipeline": active_pipeline,
            "hourly_sales": hourly_sales,
            "table_summary": {
                "total": table_total,
                "free": table_free,
                "busy": table_busy,
                "billing": table_billing,
            },
        })
