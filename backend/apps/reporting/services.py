"""Day / period report aggregation — see docs/v2/types/reporting.md."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db.models import Count, DateTimeField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Coalesce, ExtractHour, TruncDate
from django.utils import timezone

from apps.billing.models import Invoice, InvoiceLine, Payment
from apps.catalog.models import MenuItem
from apps.core import business_day
from apps.core.branch_services import get_branch_for_tenant, scope_to_branch
from apps.core.models import Branch, StaffShift, Tenant
from apps.orders.selectors import active_orders_with_items
from apps.tables.models import Table

MAX_RANGE_DAYS = 93  # inclusive
SLOW_ITEMS_LIMIT = 10
BY_ITEM_LIMIT = 500
TWOPLACES = Decimal("0.01")
ZERO_MONEY = Decimal("0.00")
ZERO_QTY = Decimal("0.000")


def _day_bounds(tenant: Tenant, day: date) -> tuple[datetime, datetime]:
    """One business day (business-day.md): ``day`` 05:00 .. next day 04:59:59.999999."""
    return business_day.day_bounds(tenant, day)


def _range_bounds(
    tenant: Tenant, date_from: date, date_to: date
) -> tuple[datetime, datetime]:
    start, _ = _day_bounds(tenant, date_from)
    _, end = _day_bounds(tenant, date_to)
    return start, end


def _money(value) -> Decimal:
    return Decimal(value or 0).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def _avg_bill(sales: Decimal, bills: int) -> Decimal:
    """sales / bills, 2 places half-up; 0.00 when there are no bills."""
    if not bills:
        return ZERO_MONEY
    return _money(Decimal(sales) / bills)


def _closed_invoices(tenant: Tenant, start: datetime, end: datetime, branch: Branch | None):
    return scope_to_branch(
        Invoice.objects.for_tenant(tenant).filter(
            status=Invoice.Status.CLOSED,
            closed_at__gte=start,
            closed_at__lte=end,
        ),
        branch,
    )


def _sales_by_hour(closed, tz: ZoneInfo, order: list[int] | None = None) -> list[dict]:
    """24 rows (clock hour of closed_at in the shop timezone), one GROUP BY query, in business-day
    order (05 .. 23, 00 .. 04 for a 05:00 day end; business-day.md)."""
    found = {
        row["hour"]: row
        for row in closed.order_by()
        .annotate(hour=ExtractHour("closed_at", tzinfo=tz))
        .values("hour")
        .annotate(bills=Count("id"), sales=Coalesce(Sum("total"), Decimal("0")))
    }
    return [
        {
            "hour": hour,
            "bills": found[hour]["bills"] if hour in found else 0,
            "sales": _money(found[hour]["sales"]) if hour in found else ZERO_MONEY,
        }
        for hour in (order or range(24))
    ]


def _sales_by_day(tenant: Tenant, closed, start_day: date, end_day: date) -> list[dict]:
    """One row per business day of the range, oldest first, one GROUP BY query. A bill's business
    day is the shop-timezone date of ``closed_at − day_end_hour`` (business-day.md), the same rule
    as the range bounds, so the rows add up to the report's totals."""
    shift = timedelta(hours=business_day.day_end_hour(tenant))
    found = {
        row["day"]: row
        for row in closed.order_by()
        .annotate(
            day=TruncDate(
                ExpressionWrapper(F("closed_at") - shift, output_field=DateTimeField()),
                tzinfo=business_day.shop_tz(tenant),
            )
        )
        .values("day")
        .annotate(bills=Count("id"), sales=Coalesce(Sum("total"), Decimal("0")))
    }
    rows = []
    day = start_day
    while day <= end_day:
        hit = found.get(day)
        rows.append(
            {
                "date": day.isoformat(),
                "bills": hit["bills"] if hit else 0,
                "sales": _money(hit["sales"]) if hit else ZERO_MONEY,
            }
        )
        day += timedelta(days=1)
    return rows


def _slow_items(
    tenant: Tenant,
    start: datetime,
    end: datetime,
    branch: Branch | None,
    limit: int = SLOW_ITEMS_LIMIT,
) -> dict:
    """Active menu items (shop-wide) with the fewest sold in range, 0 sold included.

    Sold = closed invoice lines in range, same branch scope as ``top_items``. Two queries
    (sold per item in range + active items); the merge walks the menu, never the bills.
    Returns ``slow_items`` (the first ``limit``), ``unsold_items_count`` (every active item
    with 0 sold) and ``items_sold`` (Σ quantity / line_total of every line in range).
    """
    sold_filter = {
        "invoice__status": Invoice.Status.CLOSED,
        "invoice__closed_at__gte": start,
        "invoice__closed_at__lte": end,
    }
    if branch is not None:
        sold_filter["invoice__branch"] = branch
    sold = {
        row["menu_item_id"]: row
        for row in InvoiceLine.objects.for_tenant(tenant)
        .filter(**sold_filter)
        .order_by()
        .values("menu_item_id")
        .annotate(
            quantity=Coalesce(Sum("quantity"), Decimal("0")),
            revenue=Coalesce(Sum("line_total"), Decimal("0")),
        )
    }
    rows = []
    by_item = []
    # Active items + items no longer on the menu that still sold in range (by_item only).
    for item_id, name, active, cat_id, cat_name in (
        MenuItem.objects.for_tenant(tenant)
        .filter(Q(is_active=True) | Q(id__in=[k for k in sold if k is not None]))
        .order_by()
        .values_list("id", "name", "is_active", "category_id", "category__name")
    ):
        hit = sold.get(item_id)
        row = {
            "menu_item_id": str(item_id),
            "name": name,
            "quantity": hit["quantity"] if hit else ZERO_QTY,
            "revenue": hit["revenue"] if hit else ZERO_MONEY,
        }
        if active:
            rows.append(row)
        by_item.append(
            {
                **row,
                "category_id": str(cat_id) if cat_id else None,
                "category_name": cat_name or "",
                "is_active": active,
            }
        )
    rows.sort(key=lambda r: (r["quantity"], r["name"].casefold(), r["name"], r["menu_item_id"]))
    by_item.sort(key=lambda r: (-r["quantity"], -r["revenue"], r["name"].casefold(), r["menu_item_id"]))
    return {
        # 2026-12-03: every dish, sizes merged, with its category (phone Reports, reporting.md).
        "by_item": by_item[:BY_ITEM_LIMIT],
        "slow_items": rows[:limit],
        "unsold_items_count": sum(1 for r in rows if not r["quantity"]),
        "items_sold": {
            "quantity": sum((r["quantity"] for r in sold.values()), ZERO_QTY),
            "revenue": sum((r["revenue"] for r in sold.values()), ZERO_MONEY),
        },
    }


def _compare_period(
    tenant: Tenant, start_day: date, end_day: date, branch: Branch | None
) -> dict:
    """The same number of days right before ``start_day``, same branch scope."""
    span = (end_day - start_day).days + 1
    prev_to = start_day - timedelta(days=1)
    prev_from = prev_to - timedelta(days=span - 1)
    start, end = _range_bounds(tenant, prev_from, prev_to)
    agg = _closed_invoices(tenant, start, end, branch).aggregate(
        n=Count("id"),
        sales=Coalesce(Sum("total"), Decimal("0")),
    )
    bills = agg["n"] or 0
    return {
        "date_from": prev_from.isoformat(),
        "date_to": prev_to.isoformat(),
        "closed_invoices": bills,
        "sales_total": _money(agg["sales"]),
        "avg_bill": _avg_bill(agg["sales"], bills),
    }


def resolve_report_period(
    *,
    tenant: Tenant,
    day: date | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> tuple[date, date]:
    """Return inclusive (from, to) dates in tenant calendar."""
    today = business_day.business_today(tenant)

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


def resolve_report_branch(
    *, tenant: Tenant, branch_param: str | None
) -> Branch | None:
    """None = all shops. Else active branch by id or code."""
    raw = (branch_param or "").strip()
    if not raw or raw.lower() == "all":
        return None
    found = None
    try:
        found = get_branch_for_tenant(tenant, branch_id=UUID(raw))
    except ValueError:
        found = None
    if found is None:
        found = get_branch_for_tenant(tenant, branch_code=raw)
    if found is None:
        raise ValueError("Unknown or inactive branch")
    return found


SHIFTS_MODULE = "staff.shifts"
TABLES_MODULE = "tables.floor"
STOCK_MODULE = "inventory.stock"
EXPENSES_MODULE = "expenses.book"


def net_sales_for_range(
    tenant: Tenant, start: datetime, end: datetime, branch: Branch | None
) -> dict:
    """The day report's sales figures for a window: ``sales_total`` (closed bills),
    ``credit_notes_total``, ``net_sales_total`` = the two netted, ``closed_invoices``. The
    Expenses report's "Sales" uses this, so it always equals Reports (expenses.md)."""
    from apps.fiscal.selectors import credit_note_summary

    agg = _closed_invoices(tenant, start, end, branch).aggregate(
        n=Count("id"), sales=Coalesce(Sum("total"), Decimal("0"))
    )
    cn = credit_note_summary(tenant=tenant, start=start, end=end, branch=branch)
    return {
        "closed_invoices": agg["n"] or 0,
        "sales_total": agg["sales"],
        "credit_notes_total": cn["total"],
        "net_sales_total": agg["sales"] - cn["total"],
    }


def _shift_keys(tenant: Tenant, start: datetime, end: datetime, branch: Branch | None) -> dict:
    """Shifts panel of the day report (only while Shifts is on)."""
    shifts = scope_to_branch(
        StaffShift.objects.for_tenant(tenant).filter(
            clocked_in_at__gte=start,
            clocked_in_at__lte=end,
        ),
        branch,
    )
    shifts_open_now = scope_to_branch(
        StaffShift.objects.for_tenant(tenant).filter(clocked_out_at__isnull=True),
        branch,
    ).count()
    shift_seconds = Decimal("0")
    for cin, cout in shifts.filter(clocked_out_at__isnull=False).values_list(
        "clocked_in_at", "clocked_out_at"
    ):
        if cin and cout and cout > cin:
            shift_seconds += Decimal(str((cout - cin).total_seconds()))
    return {
        "shifts_started": shifts.count(),
        "shifts_open_now": shifts_open_now,
        "shift_hours": (shift_seconds / Decimal("3600")).quantize(Decimal("0.01")),
    }


def build_day_report(
    *,
    tenant: Tenant,
    day: date | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    branch: Branch | None = None,
    include_salary_expenses: bool = False,
) -> dict:
    tz_name = tenant.timezone or "Asia/Kolkata"
    start_day, end_day = resolve_report_period(
        tenant=tenant, day=day, date_from=date_from, date_to=date_to
    )
    start, end = _range_bounds(tenant, start_day, end_day)

    closed = _closed_invoices(tenant, start, end, branch)
    inv_agg = closed.aggregate(
        n=Count("id"),
        sales=Coalesce(Sum("total"), Decimal("0")),
        tax=Coalesce(Sum("tax_amount"), Decimal("0")),
        sub=Coalesce(Sum("subtotal"), Decimal("0")),
        disc=Coalesce(Sum("discount_amount"), Decimal("0")),
        line_disc=Coalesce(Sum("line_discount_amount"), Decimal("0")),
    )

    payments = Payment.objects.for_tenant(tenant).filter(
        invoice__status=Invoice.Status.CLOSED,
        recorded_at__gte=start,
        recorded_at__lte=end,
    )
    if branch is not None:
        payments = payments.filter(invoice__branch=branch)

    by_method = {m: Decimal("0.00") for m in ("cash", "upi", "card")}
    for row in payments.values("method").annotate(
        total=Coalesce(Sum("amount"), Decimal("0"))
    ):
        method = row["method"]
        if method in by_method:
            by_method[method] = row["total"]

    payments_total = sum(by_method.values(), Decimal("0"))
    tips_agg = payments.aggregate(tips=Coalesce(Sum("tip_amount"), Decimal("0")))
    tips_total = tips_agg["tips"] or Decimal("0")

    top_filter = {
        "invoice__status": Invoice.Status.CLOSED,
        "invoice__closed_at__gte": start,
        "invoice__closed_at__lte": end,
    }
    if branch is not None:
        top_filter["invoice__branch"] = branch
    # One row per printed name (each size its own row), ranked twice: by plates, by money.
    sold_by_name = [
        {
            "name": row["name_snapshot"],
            "quantity": row["quantity"],
            "revenue": row["revenue"],
        }
        for row in InvoiceLine.objects.for_tenant(tenant)
        .filter(**top_filter)
        .order_by()
        .values("name_snapshot")
        .annotate(
            quantity=Coalesce(Sum("quantity"), Decimal("0")),
            revenue=Coalesce(Sum("line_total"), Decimal("0")),
        )
    ]
    top_items = sorted(sold_by_name, key=lambda r: (-r["quantity"], r["name"]))[:10]
    # Every row, most money first: the printed sales statement (reporting.md § Print).
    item_sales = sorted(
        sold_by_name, key=lambda r: (-r["revenue"], -r["quantity"], r["name"])
    )[:500]
    top_items_by_revenue = item_sales[:10]

    # One void = one audit row (reporting.md § Voids): the Audit log's "Voids" shows the same.
    from apps.reporting.voids import voids_summary

    void_agg = voids_summary(tenant, start, end, branch)

    # Module switches (plan-modules.md): a panel whose switch is off is left out of the
    # report (keys absent), so the dashboard and Reports never show switched-off data.
    module_keys: dict = {}
    if tenant.has_feature(SHIFTS_MODULE):
        module_keys.update(_shift_keys(tenant, start, end, branch))

    # Active orders with at least one item (an empty ticket is not an open order); the same
    # set Admin → Open orders lists (reporting.md § Open orders list).
    open_orders = active_orders_with_items(tenant, branch=branch).count()
    if tenant.has_feature(TABLES_MODULE):
        module_keys["occupied_tables"] = scope_to_branch(
            Table.objects.for_tenant(tenant).filter(
                is_active=True, status=Table.Status.OCCUPIED
            ),
            branch,
        ).count()

    if tenant.has_feature(STOCK_MODULE):
        from apps.inventory.selectors import low_stock_summary

        low = low_stock_summary(tenant, branch=branch)
        module_keys["low_stock_count"] = low["count"]
        module_keys["low_stock_sample"] = list(low["sample_names"])

    # Expenses book (expenses.md § Day report): only while the switch is on; salary only for
    # a viewer allowed to see it.
    if tenant.has_feature(EXPENSES_MODULE):
        from apps.expenses.selectors import period_summary

        module_keys["expenses"] = period_summary(
            tenant, start, end, branch, include_salary=include_salary_expenses
        )

    # Credit notes / refunds issued in the period are netted off sales (credit-notes.md).
    from apps.fiscal.selectors import credit_note_summary

    cn = credit_note_summary(tenant=tenant, start=start, end=end, branch=branch)

    branch_payload = None
    if branch is not None:
        branch_payload = {
            "id": str(branch.id),
            "code": branch.code,
            "name": branch.name,
        }

    return {
        "date": end_day.isoformat(),
        "date_from": start_day.isoformat(),
        "date_to": end_day.isoformat(),
        "timezone": tz_name,
        "currency_code": tenant.currency_code or "INR",
        "branch": branch_payload,
        "branch_scope": "branch" if branch is not None else "all",
        "closed_invoices": inv_agg["n"] or 0,
        "sales_total": inv_agg["sales"],
        "tax_total": inv_agg["tax"],
        "subtotal": inv_agg["sub"],
        "payments_by_method": by_method,
        "payments_total": payments_total,
        "tips_total": tips_total,
        "voids_count": void_agg["count"],
        "voids_qty": void_agg["qty"],
        # shifts_* / shift_hours (Shifts), occupied_tables (Tables), low_stock_* (Stock):
        # present only while that switch is on.
        **module_keys,
        "open_orders": open_orders,
        "top_items": top_items,
        "credit_notes_count": cn["count"],
        "credit_notes_total": cn["total"],
        "credit_notes_tax_total": cn["tax_total"],
        "refunds_by_method": cn["refunds_by_method"],
        "net_sales_total": inv_agg["sales"] - cn["total"],
        "net_tax_total": inv_agg["tax"] - cn["tax_total"],
        # 2026-10-24 ("better reports") — additive keys (reporting.md).
        "avg_bill": _avg_bill(inv_agg["sales"], inv_agg["n"] or 0),
        "by_hour": _sales_by_hour(closed, ZoneInfo(tz_name), business_day.hour_order(tenant)),
        # 2026-11-15: 7-day bars on the phone's Today tab (reporting.md, owner-app.md).
        "by_day": _sales_by_day(tenant, closed, start_day, end_day),
        # slow_items + 2026-10-30 unsold_items_count, items_sold (reporting.md).
        **_slow_items(tenant, start, end, branch),
        "compare": _compare_period(tenant, start_day, end_day, branch),
        "top_items_by_revenue": top_items_by_revenue,
        # 2026-11-15 printed sales statement (reporting.md § Print sales statement).
        "shop_name": tenant.name,
        "discount_total": inv_agg["disc"] + inv_agg["line_disc"],
        "item_sales": item_sales,
    }
