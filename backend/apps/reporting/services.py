"""Day report aggregation — see docs/v2/types/reporting.md."""
from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db.models import Count, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.billing.models import Invoice, InvoiceLine, Payment
from apps.core.models import Tenant
from apps.orders.models import Order
from apps.tables.models import Table


def _day_bounds(tenant: Tenant, day: date) -> tuple[datetime, datetime]:
    tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = datetime.combine(day, time.max, tzinfo=tz)
    return start, end


def build_day_report(*, tenant: Tenant, day: date | None = None) -> dict:
    tz_name = tenant.timezone or "Asia/Kolkata"
    tz = ZoneInfo(tz_name)
    if day is None:
        day = timezone.now().astimezone(tz).date()
    start, end = _day_bounds(tenant, day)

    closed = Invoice.objects.for_tenant(tenant).filter(
        status=Invoice.Status.CLOSED,
        closed_at__gte=start,
        closed_at__lte=end,
    )
    inv_agg = closed.aggregate(
        n=Count("id"),
        sales=Coalesce(Sum("total"), Decimal("0")),
        tax=Coalesce(Sum("tax_amount"), Decimal("0")),
        sub=Coalesce(Sum("subtotal"), Decimal("0")),
    )

    payments = Payment.objects.for_tenant(tenant).filter(
        invoice__status=Invoice.Status.CLOSED,
        recorded_at__gte=start,
        recorded_at__lte=end,
    )
    by_method = {m: Decimal("0.00") for m in ("cash", "upi", "card")}
    for row in payments.values("method").annotate(
        total=Coalesce(Sum("amount"), Decimal("0"))
    ):
        method = row["method"]
        if method in by_method:
            by_method[method] = row["total"]

    payments_total = sum(by_method.values(), Decimal("0"))

    top_qs = (
        InvoiceLine.objects.for_tenant(tenant)
        .filter(
            invoice__status=Invoice.Status.CLOSED,
            invoice__closed_at__gte=start,
            invoice__closed_at__lte=end,
        )
        .values("name_snapshot")
        .annotate(
            quantity=Coalesce(Sum("quantity"), Decimal("0")),
            revenue=Coalesce(Sum("line_total"), Decimal("0")),
        )
        .order_by("-quantity")[:10]
    )
    top_items = [
        {
            "name": row["name_snapshot"],
            "quantity": row["quantity"],
            "revenue": row["revenue"],
        }
        for row in top_qs
    ]

    open_orders = (
        Order.objects.for_tenant(tenant)
        .filter(
            status__in=[
                Order.Status.OPEN,
                Order.Status.IN_KITCHEN,
                Order.Status.READY,
                Order.Status.SERVED,
            ]
        )
        .count()
    )
    occupied_tables = (
        Table.objects.for_tenant(tenant)
        .filter(is_active=True, status=Table.Status.OCCUPIED)
        .count()
    )

    return {
        "date": day.isoformat(),
        "timezone": tz_name,
        "currency_code": tenant.currency_code or "INR",
        "closed_invoices": inv_agg["n"] or 0,
        "sales_total": inv_agg["sales"],
        "tax_total": inv_agg["tax"],
        "subtotal": inv_agg["sub"],
        "payments_by_method": by_method,
        "payments_total": payments_total,
        "open_orders": open_orders,
        "occupied_tables": occupied_tables,
        "top_items": top_items,
    }
