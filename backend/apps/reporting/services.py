"""Day / period report aggregation — see docs/v2/types/reporting.md."""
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

MAX_RANGE_DAYS = 93  # inclusive


def _day_bounds(tenant: Tenant, day: date) -> tuple[datetime, datetime]:
    tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = datetime.combine(day, time.max, tzinfo=tz)
    return start, end


def _range_bounds(
    tenant: Tenant, date_from: date, date_to: date
) -> tuple[datetime, datetime]:
    start, _ = _day_bounds(tenant, date_from)
    _, end = _day_bounds(tenant, date_to)
    return start, end


def resolve_report_period(
    *,
    tenant: Tenant,
    day: date | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> tuple[date, date]:
    """Return inclusive (from, to) dates in tenant calendar."""
    tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    today = timezone.now().astimezone(tz).date()

    if date_from is not None or date_to is not None:
        start = date_from or date_to or today
        end = date_to or date_from or today
    elif day is not None:
        start = end = day
    else:
        start = end = today

    if start > end:
        raise ValueError("from must be on or before to")

    span = (end - start).days + 1
    if span > MAX_RANGE_DAYS:
        raise ValueError(f"Date range max {MAX_RANGE_DAYS} days (got {span})")

    return start, end


def build_day_report(
    *,
    tenant: Tenant,
    day: date | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    tz_name = tenant.timezone or "Asia/Kolkata"
    start_day, end_day = resolve_report_period(
        tenant=tenant, day=day, date_from=date_from, date_to=date_to
    )
    start, end = _range_bounds(tenant, start_day, end_day)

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
        "date": end_day.isoformat(),
        "date_from": start_day.isoformat(),
        "date_to": end_day.isoformat(),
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
