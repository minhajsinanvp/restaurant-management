from datetime import datetime, timedelta, timezone

from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Sum

from apps.accounts.models import Role, User
from apps.billing.models import Payment
from apps.catalog.models import Category, MenuItem
from apps.floor.models import DiningTable
from apps.orders.models import Order, OrderStatus


def _day_start(dt: datetime | None = None) -> datetime:
    dt = dt or datetime.now(timezone.utc)
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)


def _revenue_for_orders(order_qs) -> int:
    return Payment.objects.filter(order__in=order_qs).aggregate(total=Sum("amount"))["total"] or 0


def build_restaurant_overview(tenant) -> dict:
    now = datetime.now(timezone.utc)
    today_start = _day_start(now)
    yesterday_start = today_start - timedelta(days=1)
    last_7_start = today_start - timedelta(days=7)
    last_30_start = today_start - timedelta(days=30)

    paid = Order.objects.filter(tenant=tenant, status=OrderStatus.PAID, closed_at__isnull=False)
    paid_today = paid.filter(closed_at__gte=today_start)
    paid_yesterday = paid.filter(closed_at__gte=yesterday_start, closed_at__lt=today_start)
    paid_7d = paid.filter(closed_at__gte=last_7_start)
    paid_30d = paid.filter(closed_at__gte=last_30_start)

    avg_duration = paid_30d.annotate(
        duration=ExpressionWrapper(F("closed_at") - F("placed_at"), output_field=DurationField())
    ).aggregate(avg=Avg("duration"))["avg"]
    avg_order_minutes = round(avg_duration.total_seconds() / 60, 1) if avg_duration else None

    orders_today = Order.objects.filter(tenant=tenant, placed_at__gte=today_start).count()
    open_orders = Order.objects.filter(
        tenant=tenant,
        status__in=[OrderStatus.OPEN, OrderStatus.SENT, OrderStatus.READY, OrderStatus.TAKEN, OrderStatus.SERVED],
    ).count()

    orders_by_day = []
    for i in range(6, -1, -1):
        start = today_start - timedelta(days=i)
        end = start + timedelta(days=1)
        day_orders = Order.objects.filter(tenant=tenant, placed_at__gte=start, placed_at__lt=end)
        day_paid = paid.filter(closed_at__gte=start, closed_at__lt=end)
        orders_by_day.append({
            "date": start.date().isoformat(),
            "orders": day_orders.count(),
            "paid_orders": day_paid.count(),
            "revenue": _revenue_for_orders(day_paid),
        })

    recent_orders = []
    for order in (
        Order.objects.filter(tenant=tenant)
        .select_related("table", "staff")
        .prefetch_related("items")
        .order_by("-placed_at")[:15]
    ):
        item_count = order.items.count()
        total = sum(i.unit_price * i.qty for i in order.items.all())
        recent_orders.append({
            "id": str(order.id),
            "table": order.table.name,
            "status": order.status,
            "staff": order.staff.username if order.staff else None,
            "item_count": item_count,
            "total": total,
            "placed_at": order.placed_at.isoformat(),
            "closed_at": order.closed_at.isoformat() if order.closed_at else None,
        })

    menu_items = list(
        MenuItem.objects.filter(tenant=tenant)
        .select_related("category")
        .order_by("-created_at")[:20]
        .values("id", "name", "price", "available", "is_veg", "category__name", "created_at")
    )
    for item in menu_items:
        item["id"] = str(item["id"])
        item["category_name"] = item.pop("category__name")
        item["created_at"] = item["created_at"].isoformat()

    staff = list(
        User.objects.filter(tenant=tenant, role=Role.STAFF)
        .order_by("name")
        .values("id", "name", "username", "is_active", "last_login_at")
    )
    for member in staff:
        member["id"] = str(member["id"])
        if member["last_login_at"]:
            member["last_login_at"] = member["last_login_at"].isoformat()

    return {
        "counts": {
            "categories": Category.objects.filter(tenant=tenant).count(),
            "menu_items": MenuItem.objects.filter(tenant=tenant).count(),
            "menu_items_available": MenuItem.objects.filter(tenant=tenant, available=True).count(),
            "staff": User.objects.filter(tenant=tenant, role=Role.STAFF).count(),
            "staff_active": User.objects.filter(tenant=tenant, role=Role.STAFF, is_active=True).count(),
            "tables": DiningTable.objects.filter(tenant=tenant).count(),
            "orders_total": Order.objects.filter(tenant=tenant).count(),
            "orders_open": open_orders,
            "orders_today": orders_today,
        },
        "revenue": {
            "today": _revenue_for_orders(paid_today),
            "yesterday": _revenue_for_orders(paid_yesterday),
            "last_7_days": _revenue_for_orders(paid_7d),
            "last_30_days": _revenue_for_orders(paid_30d),
        },
        "orders_paid": {
            "today": paid_today.count(),
            "yesterday": paid_yesterday.count(),
            "last_7_days": paid_7d.count(),
            "last_30_days": paid_30d.count(),
        },
        "avg_order_minutes": avg_order_minutes,
        "orders_by_day": orders_by_day,
        "recent_orders": recent_orders,
        "menu_items": menu_items,
        "staff": staff,
    }
